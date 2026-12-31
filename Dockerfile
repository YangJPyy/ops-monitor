FROM python:3.13-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY config.py monitor.py history.py server.py ./
COPY static/ ./static/
RUN mkdir /app/data && chown 10001:10001 /app/data
USER 10001:10001
EXPOSE 8890
CMD ["python", "server.py", "--bind", "0.0.0.0"]
