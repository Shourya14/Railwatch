FROM node:22-bookworm-slim AS web
WORKDIR /src/dashboard
COPY dashboard/package*.json ./
RUN --mount=type=secret,id=build_ca,target=/run/secrets/build_ca \
    if [ -f /run/secrets/build_ca ]; then export NODE_EXTRA_CA_CERTS=/run/secrets/build_ca; fi; \
    npm ci --no-audit --no-fund
COPY dashboard/ ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
COPY backend/requirements.txt /tmp/requirements.txt
RUN --mount=type=secret,id=build_ca,target=/run/secrets/build_ca \
    if [ -f /run/secrets/build_ca ]; then export PIP_CERT=/run/secrets/build_ca; fi; \
    pip install --no-cache-dir -r /tmp/requirements.txt && \
    useradd --create-home railwatch && mkdir /data && chown railwatch /data
ARG INSTALL_ML=false
RUN if [ "$INSTALL_ML" = "true" ]; then \
      pip install --no-cache-dir torch==2.6.0 torchvision==0.21.0 --index-url https://download.pytorch.org/whl/cpu; fi
COPY --chown=railwatch:railwatch backend backend
COPY --chown=railwatch:railwatch ml ml
COPY --from=web --chown=railwatch:railwatch /src/dashboard/dist dashboard/dist
USER railwatch
ENV RAILWATCH_DATA=/data
EXPOSE 8000
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
