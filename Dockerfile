FROM python:3.10-slim

# Install git, openssh and clean up apt cache
RUN apt-get update && \
    apt-get install -y git openssh-client procps && \
    apt-get clean && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy the repository first
COPY . .

# Install requirements
RUN pip install --no-cache-dir -r requirements.txt

# Create SSH directory and set permissions
RUN mkdir -p /root/.ssh && \
    chmod 700 /root/.ssh

# Create directories for persistent data
RUN mkdir -p /app/logs /app/memes

# Script to start bot and monitor for updates
RUN echo '#!/bin/sh\n\
set -e\n\
\n\
# Setup SSH\n\
if [ -f /root/.ssh/id_ed25519 ]; then\n\
    chown root:root /root/.ssh/id_ed25519 2>/dev/null || true\n\
    chmod 600 /root/.ssh/id_ed25519 2>/dev/null || true\n\
    ssh-keyscan -t rsa github.com >> /root/.ssh/known_hosts 2>/dev/null || true\n\
fi\n\
\n\
echo "Starting bot..."\n\
python core_bot.py &\n\
BOT_PID=$!\n\
echo $BOT_PID > /app/bot.pid\n\
echo "Bot started with PID: $BOT_PID"\n\
\n\
# Wait a bit for bot to initialize\n\
sleep 5\n\
\n\
echo "Starting update monitor..."\n\
while true; do\n\
    sleep 300\n\
    \n\
    git fetch origin main 2>/dev/null || continue\n\
    \n\
    LOCAL=$(git rev-parse @)\n\
    REMOTE=$(git rev-parse @{u})\n\
    \n\
    if [ "$LOCAL" != "$REMOTE" ]; then\n\
        echo "Updates found! Pulling changes..."\n\
        git reset --hard origin/main\n\
        \n\
        echo "Installing dependencies..."\n\
        pip install --no-cache-dir -r requirements.txt\n\
        \n\
        echo "Restarting bot..."\n\
        if [ -f /app/bot.pid ]; then\n\
            OLD_PID=$(cat /app/bot.pid)\n\
            if kill -0 $OLD_PID 2>/dev/null; then\n\
                kill $OLD_PID\n\
                wait $OLD_PID 2>/dev/null || true\n\
            fi\n\
        fi\n\
        \n\
        python core_bot.py &\n\
        BOT_PID=$!\n\
        echo $BOT_PID > /app/bot.pid\n\
        echo "Bot restarted with PID: $BOT_PID"\n\
    fi\n\
done' > /app/entrypoint.sh && \
    chmod +x /app/entrypoint.sh

CMD ["/app/entrypoint.sh"]