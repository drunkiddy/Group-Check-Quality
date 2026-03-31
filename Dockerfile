FROM python:3.11-slim

WORKDIR /app

# Upgrade pip and install poetry/requirements
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy source code
COPY . .

# Run alembic migrations and start the bot
CMD alembic upgrade head && python -m bot
