# Collection files

Files can be stored in collections. They can contain arbitrary data.

## Referring to files

Use the `file` method of a collection to access a file.

Calling the `file` method gets the file with that key, and creates an empty
file record if there is none. The file has no content until you save some.

```py
col_ref = numerous.collections.collection("my-collection")
file_ref = col_ref.file("my-file.txt")
```

To look a file up without creating it, use `find_file`. It returns `None` if
the collection has no file with that key.

```py
file_ref = col_ref.find_file("my-file.txt")
if file_ref is not None:
    data = file_ref.read_bytes()
```

## Listing and filtering files

You can list all files in a collection and also filter by specific tags.

```py
col_ref = numerous.collections.collection("my-collection")

# Iterate over all files in the collection
for file_ref in col_ref.files():
    print(file_ref.key, file_ref.get())

# Iterate over all files in the collection with the given tag
for file_ref in col_ref.files(tag_key="my-tag-key", tag_value="my-tag-value"):
    print(file_ref.key, file_ref.get())
```

Use `key_prefix` to list only files whose key starts with a prefix. The match
is exact and case-sensitive, and it combines with a tag filter.

```py
for file_ref in col_ref.files(key_prefix="runs/2026-12/"):
    print(file_ref.key)
```

## Reading and opening files

File content can be read with `read_text`, `read_bytes`, or a file-like object
can be opened with `open`.

```py
col_ref = numerous.collections.collection("my-collection")
file_ref = col_ref.file("my-file.txt")

my_text = file_ref.read_text()

my_bytes = file_ref.read_bytes()

with file_ref.open() as f:
    f.read()
```

## Saving files

Files can be saved with either of the two methods: `save` (for saving `str` or
`bytes` data directly) or `save_file` (for saving an opened IO object, e.g. a
file from the file system).

```py
col_ref = numerous.collections.collection("my-collection")
file_ref = col_ref.file("my-file.txt")

file_ref.save("my string data")
file_ref.save(b"my bytes data")
with open("some-local-file.txt", "r") as local_file:
    file_ref.save_file(local_file)
```

## Deleting files

Files can be deleted with the `delete` method.

```py
col_ref = numerous.collections.collection("my-collection")
file_ref = col_ref.file("my-file.txt")

file_ref.delete()
```

## Tagging files

Files can be tagged. Tags are used to filter files and to store
metadata about the files.

```py
col_ref = numerous.collections.collection("my-collection")
file_ref = col_ref.file("my-file")

file_ref.tag("tag-key", "tag-value")

for key, value in file_ref.tags.items():
    print(key, value)
```
