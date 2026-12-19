FROM python:3.12-slim
RUN pip install --no-cache-dir pymodbus==3.7.4
WORKDIR /app
COPY plc_sim.py /app/
CMD ["python","-u","plc_sim.py"]
