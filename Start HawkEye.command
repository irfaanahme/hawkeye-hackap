#!/bin/sh
set -eu
cd "$(dirname -- "$0")"

if ! .venv/bin/python -c 'import cv2, imageio_ffmpeg, fastapi, uvicorn' >/dev/null 2>&1; then
    case "$(uname -s):$(uname -m)" in
        Darwin:arm64)
            target=aarch64-apple-darwin
            checksum=e419bf07533bdbf48795fc793601c834dd79db57a8c49ce8e25cfe3a8639958d
            ;;
        Darwin:x86_64)
            target=x86_64-apple-darwin
            checksum=153e03197588204c04fc4c81cc4bafbfa4280222a385e4ee36a87aeec0ae63b4
            ;;
        Linux:x86_64)
            target=x86_64-unknown-linux-gnu
            checksum=bf65ac1a0af10f92c522d91ac096c7c0a39657647b155577e7836c2cbbb4526c
            ;;
        Linux:aarch64)
            target=aarch64-unknown-linux-gnu
            checksum=14590f644805a6234ffe071154340669e38137f38e60aa9629690119704107d2
            ;;
        *) printf '%s\n' "Unsupported platform. See START HERE.txt for manual setup."; exit 1 ;;
    esac
    bootstrap=".runtime/uv-$target/uv"
    if [ ! -x "$bootstrap" ]; then
        mkdir -p .runtime
        download=$(mktemp -d .runtime/download.XXXXXX)
        trap 'rm -rf -- "$download"' EXIT
        echo "First launch: downloading the Python setup tool."
        curl -fsSL --retry 2 "https://releases.astral.sh/github/uv/releases/download/0.13.10/uv-$target.tar.gz" -o "$download/uv.tar.gz"
        if command -v shasum >/dev/null 2>&1; then
            printf '%s  %s\n' "$checksum" "$download/uv.tar.gz" | shasum -a 256 -c
        else
            printf '%s  %s\n' "$checksum" "$download/uv.tar.gz" | sha256sum -c
        fi
        tar -xzf "$download/uv.tar.gz" -C .runtime
        rm -rf -- "$download"
        trap - EXIT
    fi
    export UV_PYTHON_INSTALL_DIR="$PWD/.runtime/python" UV_CACHE_DIR="$PWD/.runtime/cache" UV_SYSTEM_CERTS=true
    echo "Setting up HawkEye in this folder."
    "$bootstrap" venv --clear --python 3.12 .venv
    "$bootstrap" pip install --python .venv/bin/python --only-binary :all: --require-hashes -r portable/requirements-core.txt
fi
exec .venv/bin/python -m portable.launch "$@"
