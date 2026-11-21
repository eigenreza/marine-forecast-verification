# Pipeline and API image. ecCodes, GDAL and HDF5 come with the Python wheels.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    MFV_DATA_DIR=/data

# libexpat: GDAL inside the rasterio and pyogrio wheels; libgomp: LightGBM.
RUN apt-get update && apt-get install -y --no-install-recommends libexpat1 libgomp1 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
COPY schemas ./schemas
RUN pip install .

RUN useradd --create-home --uid 1000 mfv && mkdir -p /data && chown mfv /data
USER mfv
VOLUME ["/data"]
EXPOSE 8000

# Default: the API. The pipeline runs with `docker compose run pipeline mfv daily`.
CMD ["uvicorn", "mfv.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
