package cmd

import (
	"context"
	"errors"
	"sort"
	"strings"
	"sync"

	"github.com/thesammykins/ptv_cli/internal/model"
	"github.com/thesammykins/ptv_cli/internal/ptvapi"
)

// applyDisruptions overlays current/planned PTV disruptions onto a planned
// journey, flagging affected transit legs and collecting a journey-level
// summary. plan fetches every disruption while it routes, so the request never
// waits for routing to finish.
func applyDisruptions(resp *ptvapi.DisruptionsResponse, j *model.Journey) {

	// Index disruptions by a normalized route key ("name"/"number"), keeping
	// the API route_type to disambiguate same-named routes across modes.
	type keyed struct {
		rt  int
		dis ptvapi.Disruption
	}
	byKey := map[string][]keyed{}
	for _, list := range resp.Disruptions {
		for _, d := range list {
			for _, r := range d.Routes {
				for _, k := range routeKeys(r.RouteName, r.RouteNumber) {
					byKey[k] = append(byKey[k], keyed{rt: r.RouteType, dis: d})
				}
			}
		}
	}

	notes := map[int64]model.DisruptionNote{}
	for i := range j.Legs {
		l := &j.Legs[i]
		if l.Walk {
			continue
		}
		apiType := feedToAPIType(l.RouteType)
		seen := map[int64]bool{}
		for _, k := range routeKeys(l.RouteShortName, l.RouteLongName) {
			for _, cand := range byKey[k] {
				if apiType >= 0 && cand.rt >= 0 && cand.rt != apiType {
					continue
				}
				id := cand.dis.DisruptionID
				if seen[id] {
					continue
				}
				seen[id] = true
				l.Disrupted = true
				l.DisruptionIDs = append(l.DisruptionIDs, id)
				notes[id] = model.DisruptionNote{
					ID:            id,
					Title:         cand.dis.Title,
					Status:        cand.dis.DisruptionStatus,
					Type:          cand.dis.DisruptionType,
					URL:           cand.dis.URL,
					ServiceChange: isServiceChange(cand.dis.Title, cand.dis.DisruptionType),
				}
			}
		}
		sort.Slice(l.DisruptionIDs, func(a, b int) bool { return l.DisruptionIDs[a] < l.DisruptionIDs[b] })
	}

	for _, n := range notes {
		j.Disruptions = append(j.Disruptions, n)
	}
	sort.Slice(j.Disruptions, func(a, b int) bool { return j.Disruptions[a].ID < j.Disruptions[b].ID })
}

// routeKeys returns the normalized lookup keys for a route, derived from its
// name and number/short-name. Empty values are skipped.
func routeKeys(values ...string) []string {
	var out []string
	for _, v := range values {
		v = strings.ToLower(strings.TrimSpace(v))
		if v != "" {
			out = append(out, v)
		}
	}
	return out
}

// feedToAPIType maps a PTV GTFS feed mode to the Timetable API route_type used
// by the disruptions endpoint. Returns -1 when there is no clean mapping.
func feedToAPIType(feedMode int) int {
	switch feedMode {
	case 2: // metropolitan train
		return 0
	case 3: // metropolitan tram
		return 1
	case 4, 6, 7, 8: // metropolitan / regional bus
		return 2
	case 1, 5, 10: // V/Line train, V/Line coach, interstate train
		return 3
	case 11: // SkyBus
		return 2
	default:
		return -1
	}
}

// fetchDisruptionsByMode requests each API mode's disruptions in parallel.
// One all-mode request takes about 1.4 s and cannot fit plan's optional
// budget; per-mode requests take about 0.5 s each. Modes that fail are left
// out; an error is returned only when every mode failed.
func fetchDisruptionsByMode(ctx context.Context, client *ptvapi.Client) (*ptvapi.DisruptionsResponse, error) {
	routeTypes := []int{0, 1, 2, 3}
	var (
		mu     sync.Mutex
		wg     sync.WaitGroup
		errs   []error
		merged = &ptvapi.DisruptionsResponse{Disruptions: map[string][]ptvapi.Disruption{}}
	)
	for _, routeType := range routeTypes {
		wg.Add(1)
		go func(routeType int) {
			defer wg.Done()
			resp, err := client.DisruptionsAll(ctx, []int{routeType})
			mu.Lock()
			defer mu.Unlock()
			if err != nil {
				errs = append(errs, err)
				return
			}
			for mode, list := range resp.Disruptions {
				merged.Disruptions[mode] = append(merged.Disruptions[mode], list...)
			}
		}(routeType)
	}
	wg.Wait()
	if len(errs) == len(routeTypes) {
		return nil, errors.Join(errs...)
	}
	return merged, nil
}

// isServiceChange separates disruptions that change a trip from station
// facility notices, using PTV's disruption_type first and title words for
// types that cover both. Lift, ramp and escalator outages always count,
// because they block step-free trips. Unrecognised types count too, so a
// wrong guess shows too much rather than hiding a change.
func isServiceChange(title, disruptionType string) bool {
	text := strings.ToLower(title)
	for _, word := range []string{"lift", "ramp", "escalator", "elevator"} {
		if strings.Contains(text, word) {
			return true
		}
	}
	switch strings.ToLower(strings.TrimSpace(disruptionType)) {
	case "cancellation", "incomplete trip", "diversion", "planned diversion", "planned works", "timetable/route changes":
		return true
	case "power outage", "station detour":
		return false
	}
	for _, word := range []string{"car park", "carpark", "parking", "bike", "toilet", "entrance", "pedestrian", "subway", "access", "footpath", "ticket office", "kiosk", "eftpos", "top up", "topping up", "myki"} {
		if strings.Contains(text, word) {
			return false
		}
	}
	return true
}
