FROM julia:1.11-bookworm

RUN useradd --create-home --uid 1000 --shell /bin/bash appuser \
    && mkdir -p /app /opt/julia-depot \
    && chown -R appuser:appuser /app /opt/julia-depot

WORKDIR /app

# Keep the compiled Julia depot inside the image so containers start in seconds.
ENV JULIA_DEPOT_PATH=/opt/julia-depot
ENV JULIA_PROJECT=/app

USER appuser

# Install dependencies and precompile before copying frequently changing source files.
COPY --chown=appuser:appuser Project.toml ./
RUN julia --project=. -e ' \
    using Pkg; \
    Pkg.add(url="https://github.com/numerous-com/numerous-sdk", subdir="julia"); \
    Pkg.instantiate(); \
    Pkg.precompile()'

COPY --chown=appuser:appuser simulate.jl ./

# Trigger one compile pass of the script dependencies at image build time.
RUN julia --project=. -e 'using Numerous'

CMD ["julia", "--project=.", "simulate.jl"]
