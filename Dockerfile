FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TWIGGY_DB=/state/twiggy.sqlite PORT=3000
WORKDIR /app
COPY requirements.txt .
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1
RUN --mount=type=secret,id=proxy_ca \
    if [ -s /run/secrets/proxy_ca ]; then export PIP_CERT=/run/secrets/proxy_ca; fi && \
    pip install --no-cache-dir -r requirements.txt && \
    useradd -u 10001 -m genie && mkdir /state && chown genie /state
COPY --chown=genie:genie *.py ./
COPY --chown=genie:genie data/ data/
COPY --chown=genie:genie static/ static/
ENV GENIE_CACHE=/tmp/genie GENIE_LOCAL=1
USER genie
EXPOSE 3000
CMD ["python","run.py"]
