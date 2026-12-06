FROM {python_image}
# The Python image and every Python package are pinned (git and less come from the Debian repo).
# git: the verifier restores tests/ from the base commit. less: click's pager tests need a real pager.
RUN apt-get update && apt-get install -y --no-install-recommends git less && rm -rf /var/lib/apt/lists/*
WORKDIR /app
RUN git clone {repo_url} . \
 && git checkout {base_commit} \
 && pip install --no-cache-dir -e . {test_requirements}
