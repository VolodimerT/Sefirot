FROM python:3.12-slim
WORKDIR /app
COPY src /app/src
COPY research /app/research
ENV PYTHONPATH=/app/src:/app PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN mkdir -p /data /run/genesis && chown 10001:10001 /data
USER 10001:10001
EXPOSE 8443
ENTRYPOINT ["python", "-m", "research.genesis.dashboard"]
