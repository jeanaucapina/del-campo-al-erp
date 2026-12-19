FROM python:3.12-alpine
RUN pip install --no-cache-dir paho-mqtt==2.1.0
WORKDIR /app
COPY sim_nodo.py proceso_tanque.py /app/
ENV PYTHONUNBUFFERED=1
