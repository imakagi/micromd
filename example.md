---
title: demo
---
<h1 align="center">micromd demo</h1>

<p align="center"><img src="demo.png" width="200"></p>

[![Build](https://img.shields.io/badge/build-passing-green)](https://x.io) [![npm](https://img.shields.io/npm/v/x.svg)](https://x.io)

# Heading one
## Heading two
### Heading three
#### Heading four

Some **bold**, *italic*, ***both***, ~~strike~~, `inline code`, a [link](https://example.com/docs) and a bare https://github.com/foo/bar URL. Emoji :rocket: :tada:
Second line soft wrapped here with a very long sentence that should wrap nicely across the terminal width without breaking words in the middle of anything important okay.

> quoted text with **bold**
> second line

> [!WARNING]
> Careful with this one.

- item one
- item two
  - nested a
  - nested b
    - deep
- [x] done task
- [ ] open task

1. first
2. second
10. tenth

| Name | Qty | Notes |
|:-----|----:|:-----:|
| apple | 3 | `fruit` and **tasty** |
| banana split long cell content here that wraps | 12 | ok |

```python
def hello(name: str) -> None:
    # greet
    print(f"hi {name}", 42)
class Foo(Base): pass
```

```json
{"a": 1, "b": [true, null], "c": "str"}
```

```diff
+ added
- removed
@@ hunk
```

![local image](demo.png)

---

Done.
