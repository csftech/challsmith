FROM python:3.15-alpine
WORKDIR /app
COPY requirements.txt .
# Uses the company Nexus when the publish provides the secret, the official source otherwise.
RUN --mount=type=secret,id=pip_conf,required=false,mode=0444 \
    PIP_CONFIG_FILE=/run/secrets/pip_conf pip install --no-cache-dir -r requirements.txt
COPY entrypoint.sh app.py ./
EXPOSE 5000
ENTRYPOINT ["sh", "/app/entrypoint.sh"]
CMD ["python", "app.py"]
