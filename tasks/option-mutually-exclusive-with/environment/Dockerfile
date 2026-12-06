FROM python:3.12.16-slim
# The Python image and every Python package are pinned (git and less come from the Debian repo).
# git: the verifier restores tests/ from the base commit. less: click's pager tests need a real pager.
RUN apt-get update && apt-get install -y --no-install-recommends git less && rm -rf /var/lib/apt/lists/*
WORKDIR /app
RUN git clone https://github.com/pallets/click.git . \
 && git checkout cf19179e8e2fd54c601378cec9e0d21bb12b6fb1 \
 && pip install --no-cache-dir -e . pytest==8.4.1 iniconfig==2.3.1 packaging==26.4 pluggy==1.7.0 Pygments==2.21.0
