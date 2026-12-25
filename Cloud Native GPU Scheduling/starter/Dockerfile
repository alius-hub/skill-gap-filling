FROM python:3.12-slim
WORKDIR /app
COPY model.py server.py ./
ENV LAB_HOST=0.0.0.0 LAB_PORT=8000
USER 10001:10001
EXPOSE 8000
CMD ["python", "-B", "-u", "server.py"]
