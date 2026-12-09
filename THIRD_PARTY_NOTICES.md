# Third-party notices

## Basalt engine (upstream, downloaded separately / bundled in the portable zip)

The launcher does not embed the engine source. The portable package bundles the unmodified
prebuilt engine binaries published by the upstream project:

- Upstream: https://github.com/jesdga95/basalt
- Website: https://basalt.jgulfo.com
- License: MIT License
- Copyright (c) 2026 Jesús Gulfo

```
MIT License

Copyright (c) 2026 Jesús Gulfo

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## pywebview

The launcher renders its UI with pywebview (MIT License, Copyright (c) 2014 Roman Ishchenko).
The portable package ships a preinstalled copy in `runtime\python`.

## Pillow

Used by `splash.py` for the startup splash image (MIT-CMU License, Copyright (c) 2010 by
Jeffrey A. Clark and contributors).

## Python runtime

The portable package ships the CPython runtime (PSF License Agreement).