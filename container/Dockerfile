# `ptv server run`, for one computer to host live times and the timetable for the Android app.
# The release workflow builds this beside the programs that it tested, in amd64/ and arm64/.
FROM --platform=$BUILDPLATFORM curlimages/curl:8.24.0@sha256:7e4453d5b75226300a567e6b7b865d8c0da503d1550bbf5cd57849d69c8d9d4c AS empty
RUN mkdir /tmp/data

# ptv runs curl for everything it asks PTV, so this starts from curl's own image.
FROM curlimages/curl:8.24.0@sha256:7e4453d5b75226300a567e6b7b865d8c0da503d1550bbf5cd57849d69c8d9d4c
ARG TARGETARCH
COPY ${TARGETARCH}/ptv /usr/local/bin/ptv
COPY NOTICE /usr/local/share/doc/ptv/NOTICE
# A new volume takes its owner from this folder.
COPY --from=empty --chown=curl_user:curl_group /tmp/data /data
VOLUME /data
ENV PTV_DATA_DIR=/data PORT=8080
EXPOSE 8080
HEALTHCHECK --start-period=5s CMD ["curl", "--silent", "--fail", "--output", "/dev/null", "http://127.0.0.1:8080/health"]
ENTRYPOINT ["ptv"]
CMD ["server", "run"]
