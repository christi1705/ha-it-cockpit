FROM python:3.13-alpine
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN pip install --no-cache-dir requests==2.32.* beautifulsoup4==4.* "paho-mqtt==2.*" tzdata
WORKDIR /app
COPY app ./
CMD ["python", "main.py"]
