FROM python:3.11-slim

# System packages needed for opencv and image libs
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy code
COPY . /app

# Install Python dependencies from all subprojects
RUN pip install --upgrade pip && \
    pip install -r portal/requirements.txt && \
    pip install -r Kyc_bot_2/requirements.txt && \
    pip install -r kyc_bot_3a/requirements.txt && \
    pip install -r kyc_bot_3c/requirements.txt && \
    pip install -r kyc_bot_1/requirements.txt

ENV PYTHONUNBUFFERED=1
EXPOSE 8080

# Optional environment variables (set at run time with -e ...)
# ENV OCR_SPACE_API_KEY=
# ENV GOOGLE_VISION_API_KEY=
# ENV GOOGLE_TRANSLATE_API_KEY=

CMD ["uvicorn", "portal.app:app", "--host", "0.0.0.0", "--port", "8080", "--workers", "2"]


