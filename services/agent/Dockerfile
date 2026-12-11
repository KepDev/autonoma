FROM node:25-bookworm-slim AS nodesrc

FROM python:3.13-slim-bookworm
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# Chromium + OS deps (Python Playwright 1.49.1)
RUN playwright install --with-deps chromium
# Node.js + npm (from the official image) to run the GENERATED specs.
# Symlink the bins (do NOT COPY them: COPY dereferences symlinks and breaks
# npm's relative requires).
COPY --from=nodesrc /usr/local/bin/node /usr/local/bin/node
COPY --from=nodesrc /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx
COPY . .
CMD ["python", "-m", "autonoma.worker"]
