# Zarr arrays

You can store N-dimensional arrays, such as simulation fields, ensembles and
time series of grids, as sharded [Zarr v3](https://zarr.dev) arrays in a
collection. `CollectionZarrStore` keeps each Zarr key as a file in the
collection.

Reading a slice downloads only the chunks it touches: for each shard, its
index, then the chunks the slice needs, through HTTP `Range` requests. A slice
downloads a whole shard only when it needs every chunk in that shard.

## Installing

`CollectionZarrStore` needs the `zarr` extra, which requires Python 3.11 or
later:

```sh
pip install 'numerous[zarr]'
```

The base `numerous` package does not import Zarr.

## Creating a sharded array

Give each store its own collection. A sub-collection per simulation run works
well:

```py
import numpy as np
import zarr
from numerous.collections import collection
from numerous.collections.zarr_store import CollectionZarrStore

run = collection("simulations").collection("run-42")
store = CollectionZarrStore(run)

arr = zarr.create_array(
    store,
    name="temperature",
    shape=(8760, 512, 512),
    chunks=(24, 128, 128),
    shards=(720, 512, 512),
    dtype="float32",
    fill_value=float("nan"),
)
arr[0:720] = np.random.rand(720, 512, 512).astype("float32")
```

The write above covers one whole shard, so Zarr uploads it in a single request
without reading anything first. A write that covers part of a shard makes Zarr
download the shard, merge the new data, and upload the whole shard again.

To keep several stores in one collection, give each its own `prefix`:

```py
store = CollectionZarrStore(run, prefix="ensemble/member-3")
```

!!! warning
    Clearing a store, for example with `zarr.open_group(store, mode="w")`,
    deletes every file under its prefix. With no prefix, that is every file in
    the collection.

## Reading slices

Open the store with `read_only=True` to read:

```py
reader = CollectionZarrStore(run, read_only=True)
temperature = zarr.open_array(reader, path="temperature", mode="r")

profile = temperature[100:200, 256, 256]
```

Regions that were never written read as the array's fill value. Any other
failure, such as a network error or missing access, raises an exception and is
never turned into fill values.

## Using xarray

xarray can write to and read from the store. Consolidated metadata lets
`open_zarr` read every array's metadata from one file instead of listing the
collection:

```py
import xarray as xr

ds.to_zarr(CollectionZarrStore(run), mode="w", consolidated=True)

ds2 = xr.open_zarr(CollectionZarrStore(run, read_only=True), consolidated=True)
```

## Reading while a task writes

A reader can follow a task's output shard by shard while the task writes it.
Each shard upload is atomic, so a reader sees a shard either completely or not
at all. Follow these rules:

1. **Create the array with its final shape first**, so readers open it once.
   Growing an array (`resize` or `append`) rewrites its metadata, and readers
   must open the array again to see the new shape.
2. **Write whole shards, and write each shard once.** A shard that is rewritten
   while someone reads it can give that reader corrupt data or an error.
3. **Publish progress separately.** An unwritten shard reads as fill values,
   which looks the same as data that is really empty. After each shard, update
   a document that readers poll:

    ```py
    # In the task, after writing each shard
    arr[start:stop] = block
    run.document("progress").set({"completed_time_steps": stop})

    # In the app
    done = run.document("progress").get()["completed_time_steps"]
    latest = temperature[done - 24 : done, 256, 256]
    ```

    A reader that sees the updated document also sees the shard.

The store never remembers that a shard is missing, so a reader that polls
sees new shards as soon as they are uploaded, and reading creates no files.

## Choosing a shard size

Aim for shards of roughly 10 MB to 1 GB. Each shard is uploaded in one request,
is held in memory while it is written, and can be at most 5 GiB. Larger shards
mean fewer files; smaller shards mean less to rewrite for a partial write.
Chunks inside a shard set the smallest amount a read downloads.

## Using the store in other processes

You can pickle a store, for example to pass it to Dask workers. Each worker
then connects to the platform with its own environment, so it needs
`NUMEROUS_API_ACCESS_TOKEN` and `NUMEROUS_ORGANIZATION_ID`. Numerous apps and
tasks have both. A worker without them raises an error instead of writing to
local files.

## Running locally

Without platform credentials, collections are stored on the local file system
(see [Using the SDK locally](using_the_sdk_locally.md)), and
`CollectionZarrStore` works the same way there.
