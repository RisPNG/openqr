# OpenQR development

OpenQR is a C11/C++20 QR artwork engine with a versioned C API. [OpenQR Web](https://github.com/rispng/openqr-web) is the separate Phoenix and Ash application. The engine has no database, HTTP server, Python runtime, or BEAM dependency.

The engine owns QR planning, Reed-Solomon correction budgets, artwork scoring, rendering, image preparation, and output verification. It reuses Nayuki for encoding, ZXing-C++ for independent decoding, Blend2D for raster geometry, and native image codecs. Dependencies are pinned to source revisions and archive hashes.

## Build

Install a C++20 compiler, mise, and the tools in `mise.toml`. Windows requires Visual Studio Build Tools with the C++ workload. Linux and macOS use their native C/C++ toolchains.

```sh
mise install
mise exec -- cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
mise exec -- cmake --build build --config Release --parallel 1
mise exec -- ctest --test-dir build -C Release --output-on-failure
mise exec -- cmake --install build --config Release --prefix dist --component OpenQR
```

The installed SDK contains the shared library, CLI, C header, CMake package, and license files under `share/openqr/licenses`. Native dependencies are linked into OpenQR. The platform C/C++ runtime remains a system requirement. A first build downloads the pinned component sources.

This software is based in part on the work of the Independent JPEG Group.

The CI matrix builds and executes native tests on Windows, Linux, and macOS for x86_64 and ARM64. A matrix definition alone does not establish passing platform qualification. Local verification results should be reported separately from CI results.

## Use

```c
#include <openqr/openqr.h>
#include <stdio.h>
#include <string.h>

int main(void) {
    const char *payload = "https://example.com";
    openqr_request request;
    openqr_request_init(&request);
    request.payload = (openqr_bytes){(const uint8_t *)payload, strlen(payload)};
    request.options.version = 5;
    openqr_result *result = NULL;
    openqr_error *error = NULL;
    if (openqr_generate(&request, &result, &error) != OPENQR_OK) {
        fprintf(stderr, "%s\n", openqr_error_message(error));
        openqr_error_destroy(error);
        return 1;
    }
    openqr_entry entry;
    openqr_result_entry(result, 0, &entry);
    FILE *file = fopen("qr.png", "wb");
    if (file) {
        fwrite(entry.image.data, 1, entry.image.size, file);
        fclose(file);
    }
    openqr_result_destroy(result);
    return file ? 0 : 1;
}
```

Use `find_package(OpenQR CONFIG REQUIRED)` and link `OpenQR::openqr` from CMake. The CLI accepts `--payload`, `--reference`, `--mode`, `--version`, `--seed`, and rendering options. `openqr --help` lists the full contract. Results include image files, SVG where applicable, previews, and a JSON manifest.

Bindings live under `bindings/`: Python uses ctypes, .NET uses P/Invoke, Java uses the Foreign Function and Memory API, Rust uses the C ABI with owned result lifetimes, Go uses CGO, and Elixir uses a dirty CPU NIF. Bindings use the same native planner and verifier.

| Binding | Consumer setup |
| --- | --- |
| C or C++ | Install the SDK and link `OpenQR::openqr`, or include `openqr/openqr.h` and link the shared library. |
| Python 3.10+ | Install `bindings/python` and set `OPENQR_LIBRARY` to the SDK shared library when required. The binding has no runtime package dependencies. |
| .NET 8+ | Reference `bindings/dotnet/OpenQR/OpenQR.csproj`, use `OpenQR.Engine.Generate`, and set `OPENQR_LIBRARY` to the SDK shared library. |
| Java 22+ | Compile `bindings/java/src/main/java/org/openqr/OpenQR.java`, construct `new OpenQR(Path.of(libraryPath))`, and run with `--enable-native-access=ALL-UNNAMED`. |
| Rust 1.85+ | Use `bindings/rust` as a path dependency and set `OPENQR_LIB_DIR` to the SDK library directory. The platform loader must also find the shared library at runtime. |
| Go | Use the module in `bindings/go`, enable CGO, and set `CGO_CFLAGS` and `CGO_LDFLAGS` to the SDK include and library directories. Use a C compiler compatible with the target SDK. |
| Elixir 1.18+ | Add `{:openqr_engine, path: "../openqr/bindings/elixir"}`. Mix builds the native binding. Set `OPENQR_SDK_DIR` to an installed SDK to compile only the binding, or `OPENQR_SOURCE_DIR` to use another complete engine checkout. |

Use the style catalog and SVG preview APIs for selectors in a host application. Those previews come from the same geometry used to render QR output. Rust borrows result buffers until its batch is dropped. The managed bindings copy buffers before releasing the native result.

```python
from openqr import generate

batch = generate("https://example.com", version=5, seed=42)
with open("qr.png", "wb") as output:
    output.write(batch.results[0].image)
```

```elixir
{:ok, batch} = OpenQR.Engine.generate("https://example.com", version: 5, seed: 42)
File.write!("qr.png", hd(batch.results).image)
```

### Picture

Picture places the image beneath the QR pattern. Use `--eye-frame` for the borders of the finder and alignment patterns and `--eye-ball` for their centres. They default to Beaded (`dots`) and Linked dots (`small-dots`). Run `openqr --styles` for the shape IDs. Only Mosaic has a body shape to follow.

```sh
openqr --payload "https://example.com" --mode picture --reference photo.png --eye-frame rounded --eye-ball circle --output out
```

Each part of an eye takes its colour from the image underneath it. Where the image is transparent, the engine uses the same grey as Mosaic with a transparent logo background. The image shows through the smaller alignment patterns. The engine lightens the image between the border and centre of each pattern to keep them distinct. The three large corner patterns keep their white gaps. The engine can darken the eyes to keep the code readable. With an animated image, the colours follow each frame. The engine checks that the download and preview both scan to the original payload.

### Stamps

The Stamps mode repeats a still image across the dark modules of a QR code. It keeps the uploaded background and any transparency. The engine fits the largest copies first, matching their outlines to groups of dark modules, then uses smaller copies in the gaps. For narrow or hollow shapes, it can overlap copies of the same image within a module to keep the code readable. It adjusts the brightness of the small copies and leaves the large centre image at the requested brightness. The small copies can face any direction. The seed controls their arrangement, sizes and angles.

```sh
openqr --payload "https://example.com" --mode stamps --reference logo.png --version 5 --seed 42 --output out
```

Choose the border and centre of each finder and alignment pattern independently with `--eye-frame` and `--eye-ball`. Both default to `stamp`, which draws that part with copies of the image. The other choices match the Mosaic eye shapes, with `stamp` taking the place of `follow-body`. With a transparent logo background, the engine uses the average colour of the visible reference pixels for these shapes, weighted by opacity. With a solid logo background it uses the chosen colour.

Select `OPENQR_STAMPS` in C. The centre image is on by default. To turn it off, set `OPENQR_STAMP_NO_CENTER` or pass `--no-stamp-center` on the command line. For a rounded frame around a stamped centre, use `mode="stamps", eye_frame="rounded", eye_ball="stamp"` in Python or `OpenQR.Engine.generate("QR", mode: :stamps, reference: File.read!("logo.png"), eye_frame: "rounded", eye_ball: "stamp")` in Elixir.

The engine centres the visible bounds on both axes and keeps the proportions and scale of the crop where possible. It tries the standard QR masks and four orientations of the code, keeping the large image upright and free of QR marks. It fits smaller stamps around the outline and leaves enclosed holes clear. If the requested size uses too much error correction, it tries smaller sizes. It skips the version if no centred layout scans within the recovery reserve. `artwork_fraction` gives the longer side of the visible image as a fraction of the code width, excluding the quiet zone. `block_errors` and `changed_codewords` count the codewords that differ between the scanned symbol and the encoded QR code.

With the centre image off, the engine uses the Mosaic target and layout ranking. Larger stamps trace the image and smaller ones fill the surrounding modules. `target_preview` shows the target and `artwork_fraction` is zero. Both layouts must decode with local thresholding and stay within the recovery reserve before the engine writes and verifies the PNG.

## Public contract

Initialise requests and options with their API functions. `version = 0` searches all 40 versions and returns successful entries with reasons for skipped versions. Payloads are pointer-length byte spans, so embedded NUL bytes and leading or trailing whitespace are preserved. Style IDs are discoverable through the API. Seed zero is valid when `OPENQR_SEED_SET` is present.

Error correction searches H, Q, M, then L by default. Set exactly one `OPENQR_ERROR_CORRECTION_L`, `OPENQR_ERROR_CORRECTION_M`, `OPENQR_ERROR_CORRECTION_Q`, or `OPENQR_ERROR_CORRECTION_H` flag to restrict generation to that level. Explicit levels never fall back or boost to another level. The CLI accepts `--error-correction L|M|Q|H`. Python and Elixir accept `error_correction="M"` and `error_correction: "M"`, respectively. Recovery reserves still apply to every block, so a selected level may not fit a chosen version. The flags preserve ABI version 1 and its request and options layouts.

Input spans are borrowed only for the synchronous generation call. A result owns its images, previews, SVG, payloads, block arrays, and text views. Those views remain valid until `openqr_result_destroy`. Errors have their own `openqr_error_destroy`. Allocations are freed by the library that created them. Independent requests can run concurrently. No C++ exception crosses the C boundary.

`openqr_inspect_image` decodes a still image into unchanged RGBA pixels and checks its QR content against the expected payload bytes with the same independent decoder used during generation. Inspection returns dimensions and a verification flag. A readable image with different or unreadable QR content returns `verified = 0`. The pixel buffer is owned by the caller, remains valid until `openqr_buffer_destroy`, and is read through `openqr_buffer_bytes`. The Elixir binding exposes this as `OpenQR.Engine.inspect_image(encoded, expected_payload)`, returning `{:ok, %{pixels: pixels, width: width, height: height, verified: verified}}` or `{:error, reason}`. Image input limits apply, and animated images are rejected.

Reference input supports PNG/APNG, JPEG, WebP, GIF, and ICO. Mosaic mode accepts still artwork. Picture mode accepts animation and retains timing and looping in GIF output. PNG candidates are checked before lossless compression so unreadable rasters can be rejected early. Each result is accepted only after decoding every serialized frame and matching its actual payload bytes. Mosaic SVG uses the same prepared geometry and is written only after raster verification. Recovery reserves apply independently to each Reed-Solomon block. The quiet zone is white and four modules wide.

Mosaic compares the composited artwork, before contrast and brightness adjustments, to the visible logo backdrop in [OKLab](https://bottosson.github.io/posts/oklab/). Transparent uses white. When an uploaded background image covers the solid colour, the covered area is treated as artwork and the hidden solid colour has no influence. The planner spends its existing edit budget on light space where the artwork is close to the backdrop. Remaining dark marks in those areas use a quieter tone. A completely matching image uses an ordinary QR layout. This keeps near-white interiors open against a white backdrop and reduces ink on a red field when the backdrop is set to a similar red, while allowing pale shades that differ from the backdrop to remain visible.

With colour enabled and visible artwork, every dark Mosaic module uses the local artwork palette, including the finder frames, finder centres, and alignment marks. Eye styles drawn as a single shape use the colour sampled at the finder centre. The white canvas, finder gaps, and quiet zone stay white. The exposure search darkens the shared palette if needed to verify the output. As in [QR Images](https://doi.org/10.1109/TIP.2014.2321501), visual colour matching and QR luminance are separate concerns. The current acceptance check decodes the prepared raster and verifies its payload, rather than promising a particular camera or print result.

References are limited to 10 MiB, 16 million pixels per source frame, and 60 frames. Animated references are normalised one frame at a time. Picture output is limited to 100 million aggregate pixels. The reusable reference output contains normalised artwork before contrast and brightness, with alpha retained. Backgrounds, contrast, brightness, colour, and artistic styles are explicit inputs.

Website discovery, icon downloading, authentication, and persistence belong to the host application. A host can fetch an icon once and pass its bytes as artwork. This keeps network policy and credentials outside the processing library.

## Reference fidelity

OpenQR extends Nayuki's encoder to track module roles, codeword ownership, block capacities, and payload capacity. When the terminator ends on a byte boundary and space remains, the encoder inserts a zero codeword to match Segno's fixed-mask matrices. The GIF quantizer uses Pillow's C code without the Python runtime.

The implementation retains the ordered correction-level search, mask and rotation candidates, per-block codeword budgets, artwork fractions, exposure retries, and verified-frame acceptance. Source-derived native tests cover fixed-mask encoding across all QR versions, block ownership, seeded random sequences, planner edits, scoring, and image processing. Integration tests exercise the public C API through Python and decode outputs with an independent ZXing installation.

The native rasterizer, automatic encoder mask selection, and GIF palette generation can produce different pixels or accepted candidates from branded-qr. Reusable input is consistently normalised across callers. URL variation covers the existing website-input fixtures, while full IDNA2003 normalisation, Nameprep, and bidirectional round-trip equivalence have not been established. These are explicit native contract choices. A passing native test suite does not establish byte-for-byte equivalence with every original image.

```sh
mise exec -- uv venv build/test-env
mise exec -- uv pip sync --python build/test-env/bin/python --require-hashes tests/requirements.txt
mise exec -- build/test-env/bin/python -m pytest -q -p no:cacheprovider --basetemp=build/test-tmp tests
```

On Windows, use `build/test-env/Scripts/python.exe`. Set `OPENQR_LIBRARY` when the native library is outside the standard build or system library paths. The CLI uses an embedded UTF-8 process manifest, supported on Windows 10 version 1903 and later, so payloads and file paths retain Unicode without changing the system locale.
