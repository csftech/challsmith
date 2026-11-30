FROM golang:1.27-alpine AS build
WORKDIR /src
COPY . .
# GOPROXY/GOSUMDB come only from secrets (never a layer); modules and build cache are cache mounts.
RUN --mount=type=secret,id=goproxy,env=GOPROXY,required=false \
    --mount=type=secret,id=gosumdb,env=GOSUMDB,required=false \
    --mount=type=cache,target=/go/pkg/mod \
    --mount=type=cache,target=/root/.cache/go-build \
    set -e; for n in single multi; do \
      CGO_ENABLED=0 GOOS=linux GOTOOLCHAIN=local go build -o "/out/$n/main" "./$n"; \
    done

FROM scratch
COPY --from=build /out/ /
