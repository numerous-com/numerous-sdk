FROM julia:1.11-bookworm

WORKDIR /app

# Keep the compiled Julia depot inside the image so containers start in seconds.
ENV JULIA_DEPOT_PATH=/opt/julia-depot
ENV JULIA_PROJECT=/app

# Install dependencies and precompile before copying frequently changing source files.
COPY Project.toml ./
RUN julia --project=. -e ' \
    using Pkg; \
    Pkg.add(url="https://github.com/numerous-com/numerous-sdk", subdir="julia"); \
    Pkg.instantiate(); \
    Pkg.precompile()'

COPY simulate.jl ./

# Trigger one compile pass of the script dependencies at image build time.
RUN julia --project=. -e 'using Numerous'

CMD ["julia", "--project=.", "simulate.jl"]
