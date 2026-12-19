FROM python:3.12-slim
RUN pip install --no-cache-dir asyncua==2.2.0 pymodbus==3.16.3   # pymodbus: pasarela Modbus → OPC UA
COPY server.py /app/server.py
CMD ["python", "/app/server.py"]
