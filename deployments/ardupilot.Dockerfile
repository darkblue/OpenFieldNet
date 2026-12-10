FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS upstream
ARG TARGETARCH
ADD --checksum=sha256:7862662092edc2861fc03da3d6fb2f0136d1670e563ca324eb52c1a324d1e14b https://firmware.ardupilot.org/Copter/stable-4.6.3/SITL_x86_64_linux_gnu/arducopter /arducopter
RUN test "$TARGETARCH" = amd64 && chmod 0555 /arducopter

FROM runtime
USER root
COPY --from=upstream /arducopter /sim/arducopter
COPY configs/arducopter-defaults.parm /sim/defaults.parm
RUN mkdir -p /state && chown 10001:10001 /state
ENV OFN_ARDU_STATE=/state
USER 10001:10001
CMD ["python","-m","ofn_mavlink.link","ingress","--source","arducopter","--ardu-build","/sim"]
