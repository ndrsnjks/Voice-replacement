FROM python:3.11-slim

# Install system dependencies.  ffmpeg is required by moviepy/pydub to handle
# audio and video.  We also install git in case future dependencies require it.
RUN apt-get update && \
    apt-get install -y --no-install-recommends ffmpeg git && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy dependency definitions and install them separately so Docker can cache
# this layer unless requirements change.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Copy the worker source code.
COPY . .

# The default entrypoint simply runs the main script.  Cloud Run Jobs will
# override this if configured differently.
ENTRYPOINT ["python", "main.py"]