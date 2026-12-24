from concurrent.futures import ThreadPoolExecutor
import io
import hashlib
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

import numpy as np
from PIL import Image, ImageDraw, ImageSequence
import pytest
import zxingcpp

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bindings" / "python"))
from openqr import Engine, OpenQRError


@pytest.fixture(scope="session")
def engine():
    return Engine()


@pytest.fixture(scope="session")
def reference_png():
    image = Image.new("RGBA", (128, 96), (240, 240, 240, 0))
    drawing = ImageDraw.Draw(image)
    drawing.rectangle((32, 16, 95, 79), fill=(15, 50, 80, 255))
    drawing.ellipse((43, 28, 83, 68), fill=(230, 235, 240, 255))
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def decode_frames(data, expected):
    with Image.open(io.BytesIO(data)) as image:
        durations = []
        for frame in ImageSequence.Iterator(image):
            pixels = frame.convert("RGB")
            codes = []
            for binarizer in (zxingcpp.Binarizer.LocalAverage, zxingcpp.Binarizer.GlobalHistogram):
                codes.extend(zxingcpp.read_barcodes(pixels, formats=zxingcpp.BarcodeFormat.QRCode, binarizer=binarizer))
            assert any(code.bytes == expected for code in codes)
            durations.append(frame.info.get("duration"))
        return durations, image.info.get("loop")


def vector_geometry_digest(data):
    document = ET.fromstring(data)
    geometry = []
    for element in document.iter():
        attributes = {}
        for key, value in element.attrib.items():
            if key in ("d", "points", "viewBox"):
                attributes[key] = [token if token.isalpha() else round(float(token), 7) for token in re.findall(r"[A-Za-z]|[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?", value)]
            elif key in ("x", "y", "cx", "cy", "rx", "ry", "width", "height") and value != "100%":
                attributes[key] = round(float(value), 7)
            else:
                attributes[key] = value
        geometry.append((element.tag.rsplit("}", 1)[-1], attributes))
    return hashlib.sha256(json.dumps(geometry, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


@pytest.mark.parametrize("scale", [3, 12])
def test_all_versions_are_independently_decodable_with_white_quiet_zone(engine, scale):
    batch = engine.generate("QR", scale=scale, seed=42)
    assert {entry.version for entry in batch.results} == set(range(1, 41))
    assert batch.skipped == ()
    for entry in batch.results:
        assert entry.verified_frames == entry.total_frames == 1
        assert entry.payload == b"QR"
        decode_frames(entry.image, entry.payload)
        with Image.open(io.BytesIO(entry.image)) as image:
            assert image.size == ((25 + 4 * entry.version) * scale,) * 2
            pixels = np.asarray(image.convert("RGB"))
            border = 4 * scale
            assert np.all(pixels[:border] == 255)
            assert np.all(pixels[-border:] == 255)
            assert np.all(pixels[:, :border] == 255)
            assert np.all(pixels[:, -border:] == 255)
        vector = ET.fromstring(entry.svg)
        assert vector.tag == "{http://www.w3.org/2000/svg}svg"
        assert tuple(map(int, vector.attrib["viewBox"].split())) == (0, 0, 25 + 4 * entry.version, 25 + 4 * entry.version)


@pytest.mark.parametrize("category", ["body", "eye_frame", "eye_ball"])
def test_each_published_style_produces_a_verified_artifact(engine, category):
    options_key = "body_shape" if category == "body" else category
    catalog = engine.styles(category)
    assert catalog
    for key, label in catalog.items():
        assert key and label
        entry = engine.generate("https://example.com/style#keep", version=19, seed=42, **{options_key: key}).results[0]
        assert entry.svg is not None, (category, key)
        decode_frames(entry.image, entry.payload)
        assert entry.changed_codewords == 0
        assert all(error == 0 for error in entry.block_errors)


@pytest.mark.parametrize("category", ["body", "eye_frame", "eye_ball"])
def test_style_previews_match_source_geometry_and_own_their_memory(engine, category):
    vectors = json.loads((Path(__file__).parent / "style_vectors.json").read_text())["geometry"][category]
    assert set(engine.styles(category)) - {"follow-body"} == set(vectors)
    previews = [engine.style_preview(category, key) for key in vectors]
    for (key, expected), preview in zip(vectors.items(), previews):
        assert vector_geometry_digest(preview) == expected, (category, key)
        root = ET.fromstring(preview)
        assert root.attrib["width"] == root.attrib["height"] == "88"
    assert len(set(previews)) == len(previews)


@pytest.mark.parametrize("eyes, modules", [({"eye_frame": "follow-body"}, 24), ({"eye_ball": "follow-body"}, 9), ({"eye_frame": "follow-body", "eye_ball": "follow-body"}, 33)])
def test_follow_body_eyes_preserve_finder_modules_with_selected_body_geometry(engine, eyes, modules):
    entry = engine.generate("https://openqr.my", version=8, scale=3, seed=42, body_shape="circle", **eyes).results[0]
    decode_frames(entry.image, entry.payload)
    vector = ET.fromstring(entry.svg)
    finder_modules = [element for element in vector if element.tag.endswith("}ellipse") and 4 <= float(element.attrib["cx"]) < 11 and 4 <= float(element.attrib["cy"]) < 11]
    assert len(finder_modules) == modules
    assert all(float(element.attrib["rx"]) == float(element.attrib["ry"]) == 0.5 for element in finder_modules)
    assert entry.verified_frames == entry.total_frames == 1
    assert entry.changed_codewords == 0


def test_follow_body_eyes_keep_existing_rounded_module_geometry(engine):
    legacy = engine.generate("https://openqr.my", version=3, scale=3, seed=42).results[0]
    inherited = engine.generate("https://openqr.my", version=3, scale=3, seed=42, eye_frame="follow-body", eye_ball="follow-body").results[0]
    assert inherited.image == legacy.image
    assert inherited.svg == legacy.svg
    assert engine.style_preview("eye_frame", "follow-body") == engine.style_preview("eye_frame", "rounded-dots")
    assert engine.style_preview("eye_ball", "follow-body") == engine.style_preview("eye_ball", "dots")


@pytest.mark.parametrize("eye_frame, eye_ball", [("follow-body", "follow-body"), ("square", "small-dots")])
def test_mosaic_finder_frames_and_balls_follow_local_artwork_colors(engine, eye_frame, eye_ball):
    source = Image.new("RGB", (256, 256))
    corner_colors = ((244, 146, 152), (127, 210, 77), (101, 168, 239), (231, 184, 82))
    for corner, color in enumerate(corner_colors):
        row, column = divmod(corner, 2)
        source.paste(color, (column * 128, row * 128, (column + 1) * 128, (row + 1) * 128))
    data = io.BytesIO()
    source.save(data, format="PNG")

    scale = 12
    payload = b"https://example.com/illustration"
    entry = engine.generate(payload, data.getvalue(), version=8, scale=scale, seed=42,
                            body_shape="circle", eye_frame=eye_frame, eye_ball=eye_ball).results[0]
    decode_frames(entry.image, payload)
    with Image.open(io.BytesIO(entry.image)) as image:
        modules = np.asarray(image.convert("RGB"))[4 * scale + scale // 2:-4 * scale:scale, 4 * scale + scale // 2:-4 * scale:scale]
    svg_fills = {element.get("fill") for element in ET.fromstring(entry.svg)}
    finder = np.ones((7, 7), dtype=bool)
    finder[1:-1, 1:-1] = False
    finder[2:-2, 2:-2] = True
    finder_count = 0
    for corner, color in enumerate(corner_colors):
        row, column = divmod(corner, 2)
        y, x = row * (len(modules) - 7), column * (len(modules) - 7)
        sample = modules[y:y + 7, x:x + 7]
        if not np.array_equal(np.any(sample < 255, axis=2), finder):
            continue
        finder_count += 1
        body_rows = slice(-16, -8) if row else slice(8, 16)
        body_columns = slice(-16, -8) if column else slice(8, 16)
        nearby = modules[body_rows, body_columns]
        body_ink = nearby[np.any(nearby < 255, axis=2)]
        assert len(body_ink) > 0
        ink = body_ink[0]
        assert np.all(sample[finder] == ink)
        assert np.ptp(ink) >= 10
        np.testing.assert_array_equal(np.argsort(ink), np.argsort(color))
        assert "#" + bytes(ink).hex() in svg_fills
    assert finder_count == 3


@pytest.mark.parametrize("payload", [b" leading and trailing \t\r\n", b"a\x00b\x01\x1f", "Contact: \u674e\u534e, caf\u00e9@\u4f8b\u5b50.test", "https://example.com/page?x=%20&y=1#exact"])
def test_literal_payload_bytes_survive_generation_and_serialization(engine, payload):
    expected = payload.encode("utf-8") if isinstance(payload, str) else payload
    entry = engine.generate(payload, version=8, seed=0).results[0]
    assert entry.payload == expected
    decode_frames(entry.image, expected)


@pytest.mark.parametrize("filename", ["lego.ico", "playstation.jpg", "shopify.png"])
def test_existing_logo_fixtures_and_reed_solomon_reserve(engine, filename):
    source = (Path(__file__).parent / "fixtures" / filename).read_bytes()
    batch = engine.generate("https://example.com", source, version=8, scale=6, seed=42, color=False, recovery_margin=2)
    entry = batch.results[0]
    assert batch.reference_input and batch.reference_preview
    assert entry.target_preview
    assert entry.artwork_fraction is not None
    assert len(entry.block_errors) == len(entry.block_capacities) > 0
    assert entry.changed_codewords == sum(entry.block_errors)
    assert all(0 <= errors <= capacity - 2 for errors, capacity in zip(entry.block_errors, entry.block_capacities))
    decode_frames(entry.image, entry.payload)


def test_lego_mosaic_alignment_pattern_follows_local_artwork_color(engine):
    source = (Path(__file__).parent / "fixtures" / "lego.ico").read_bytes()
    payload = b"lego.com"
    scale = 12
    entry = engine.generate(payload, source, version=6, scale=scale, seed=42,
                            body_shape="circle", eye_frame="follow-body", eye_ball="small-dots").results[0]
    decode_frames(entry.image, payload)
    assert all(errors <= capacity - 2 for errors, capacity in zip(entry.block_errors, entry.block_capacities))

    with Image.open(io.BytesIO(entry.image)) as image:
        pixels = np.asarray(image.convert("RGB"))
    border = 4 * scale
    assert np.all(pixels[:border] == 255)
    assert np.all(pixels[-border:] == 255)
    assert np.all(pixels[:, :border] == 255)
    assert np.all(pixels[:, -border:] == 255)
    center_offset = border + scale // 2
    modules = pixels[center_offset:-border:scale, center_offset:-border:scale]

    alignment = np.ones((5, 5), dtype=bool)
    alignment[1:-1, 1:-1] = False
    alignment[2, 2] = True
    centers = (6, len(modules) - 7)
    patterns = []
    for y in centers:
        for x in centers:
            sample = modules[y - 2:y + 3, x - 2:x + 3]
            if np.array_equal(np.any(sample < 255, axis=2), alignment):
                patterns.append(sample[alignment])
    assert len(patterns) == 1
    red, green, blue = patterns[0].T
    assert np.all((red > green) & (red > blue))


def test_mosaic_distinguishes_pale_reference_colors_without_losing_the_payload(engine):
    source = Image.new("RGB", (512, 512), (255, 224, 238))
    drawing = ImageDraw.Draw(source)
    drawing.ellipse((132, 92, 380, 401), fill=(255, 224, 184))
    drawing.rectangle((125, 54, 393, 122), fill=(40, 40, 40))
    data = io.BytesIO()
    source.save(data, format="PNG")

    payload = b"https://example.com/portrait"
    entry = engine.generate(payload, data.getvalue(), version=14, scale=12, seed=42,
                            body_shape="circle", eye_frame="follow-body", eye_ball="small-dots").results[0]
    decode_frames(entry.image, payload)
    assert all(errors <= capacity - 2 for errors, capacity in zip(entry.block_errors, entry.block_capacities))

    with Image.open(io.BytesIO(entry.image)) as image:
        modules = np.asarray(image.convert("RGB"), dtype=int)[54:-48:12, 54:-48:12]
    pink = modules[26:44, 9:16].reshape(-1, 3)
    peach = modules[26:44, 29:44].reshape(-1, 3)
    pink = pink[np.any(pink < 255, axis=1)]
    peach = peach[np.any(peach < 255, axis=1)]

    assert len(pink) > 10 and len(peach) > 10
    assert (pink[:, 2] - pink[:, 0]).mean() > (peach[:, 2] - peach[:, 0]).mean() + 15


@pytest.mark.parametrize(("background", "matte", "artwork"), [
    ("transparent", (248, 249, 248), (252, 175, 123)),
    ("#ffffff", (248, 249, 248), (252, 175, 123)),
    ("#ed1c24", (240, 35, 41), (255, 255, 255)),
])
def test_mosaic_uses_fewer_dark_modules_for_colors_close_to_the_matte(engine, background, matte, artwork):
    source = Image.new("RGB", (512, 512), matte)
    drawing = ImageDraw.Draw(source)
    drawing.rounded_rectangle((80, 80, 430, 360), radius=42, outline=(41, 55, 100), width=26)
    drawing.rectangle((170, 155, 350, 282), fill=artwork)
    data = io.BytesIO()
    source.save(data, format="PNG")

    payload = b"https://openqr.my"
    options = dict(version=14, scale=12, seed=42, body_shape="circle",
                   eye_frame="follow-body", eye_ball="small-dots", background_color=background)
    batch = engine.generate(payload, data.getvalue(), **options)
    entry = batch.results[0]
    decode_frames(entry.image, payload)
    assert all(errors <= capacity - 2 for errors, capacity in zip(entry.block_errors, entry.block_capacities))

    with Image.open(io.BytesIO(entry.image)) as image:
        modules = np.asarray(image.convert("RGB"), dtype=int)[54:-48:12, 54:-48:12]
    dark = np.min(modules, axis=2) < 230
    matte_density = dark[52:65, 10:61].mean()
    artwork_density = dark[23:39, 26:47].mean()
    assert matte_density < 0.39
    assert artwork_density > matte_density + 0.07

    regenerated = engine.generate(payload, batch.reference_input, **options).results[0]
    assert regenerated.image == entry.image


def test_flat_matte_does_not_trigger_artwork_search(engine):
    source = Image.new("RGBA", (48, 32), (242, 39, 44, 255))
    data = io.BytesIO()
    source.save(data, format="PNG")
    payload = b"Blank matte"
    options = {"version": 10, "seed": 42, "background_color": "#ed1c24"}
    plain = engine.generate(payload, **options).results[0]
    matched = engine.generate(payload, data.getvalue(), **options).results[0]

    decode_frames(matched.image, payload)
    assert matched.image == plain.image
    assert matched.layout_attempts == plain.layout_attempts
    assert matched.changed_codewords == 0


def test_mosaic_ignores_a_solid_color_hidden_by_an_opaque_backdrop_image(engine):
    source = io.BytesIO()
    background = io.BytesIO()
    Image.new("RGBA", (128, 128), (0, 0, 0, 0)).save(source, format="PNG")
    Image.new("RGBA", (128, 128), (237, 28, 36, 255)).save(background, format="PNG")
    payload = b"Opaque backdrop"
    options = dict(version=8, seed=42, background_image=background.getvalue())
    red = engine.generate(payload, source.getvalue(), background_color="#ed1c24", **options).results[0]
    blue = engine.generate(payload, source.getvalue(), background_color="#3030ab", **options).results[0]
    decode_frames(red.image, payload)
    assert red.image == blue.image
    assert red.changed_codewords == blue.changed_codewords > 0


def test_ink_in_a_near_red_region_stays_light_even_when_those_are_the_only_two_colors(engine):
    source = io.BytesIO()
    image = Image.new("RGB", (128, 128), (237, 28, 36))
    ImageDraw.Draw(image).rectangle((64, 0, 127, 127), fill=(218, 21, 27))
    image.save(source, format="PNG")
    payload = b"Subtle red"
    entry = engine.generate(payload, source.getvalue(), version=8, scale=12, seed=42,
                            background_color="#ed1c24").results[0]
    decode_frames(entry.image, payload)
    with Image.open(io.BytesIO(entry.target_preview)) as target:
        assert target.convert("RGB").getcolors() == [(target.width * target.height, (255, 255, 255))]


def test_stamp_versions_preserve_payload_quiet_zone_and_recovery_reserve(engine, reference_png):
    payload = b"QR"
    batch = engine.generate(payload, reference_png, mode="stamps", seed=42, scale=3)
    assert {entry.version for entry in batch.results} == set(range(1, 41))
    for entry in batch.results:
        assert entry.mode == "stamps"
        assert entry.artwork_fraction > 0
        assert entry.verified_frames == entry.total_frames == 1
        assert entry.image_format == "PNG" and entry.svg is None
        assert entry.payload == payload
        decode_frames(entry.image, payload)
        decode_frames(entry.preview, payload)
        assert sum(entry.block_errors) == entry.changed_codewords
        assert all(used <= capacity - 2 for used, capacity in zip(entry.block_errors, entry.block_capacities, strict=True))
        with Image.open(io.BytesIO(entry.image)) as image:
            rgb = np.asarray(image.convert("RGB"))
            assert np.all(rgb[:12] == 255) and np.all(rgb[-12:] == 255)
            assert np.all(rgb[:, :12] == 255) and np.all(rgb[:, -12:] == 255)


def test_stamp_layout_replays_and_each_design_control_changes_the_intended_region(engine):
    source = (Path(__file__).parent / "fixtures" / "shopify.png").read_bytes()
    payload = b"  Stamps\0\n"
    options = dict(mode="stamps", version=4, seed=0, scale=12)
    batch = engine.generate(payload, source, **options)
    original, = batch.results
    assert original.changed_codewords > 0 and original.artwork_fraction > 0
    assert engine.generate(payload, batch.reference_input, **options).results == batch.results
    assert engine.generate(payload, source, **options, eye_frame="stamp", eye_ball="stamp").results == batch.results

    for change in ({"stamp_center": False}, {"randomize_seed": True}):
        entry, = engine.generate(payload, source, **options, **change).results
        assert entry.image != original.image
        decode_frames(entry.image, payload)
        if "randomize_seed" in change:
            assert entry.seed != original.seed
        else:
            assert entry.changed_codewords > 0 and entry.artwork_fraction == 0
            assert entry.target_preview == engine.generate(payload, source, version=4, seed=0).results[0].target_preview


@pytest.mark.parametrize("background,expected", [("transparent", (30, 60, 90)), ("#243B58", (36, 59, 88))])
def test_stamp_eyes_use_visible_reference_color_or_explicit_logo_color(engine, background, expected):
    source = Image.new("RGBA", (512, 512), (255, 110, 45, 0))
    draw = ImageDraw.Draw(source)
    draw.rectangle((64, 96, 191, 415), fill=(10, 40, 70, 255))
    draw.rectangle((192, 96, 447, 415), fill=(50, 80, 110, 128))
    encoded = io.BytesIO()
    source.save(encoded, format="PNG")
    unit = 12
    for frame, ball in [("square", "stamp"), ("stamp", "circle"), ("square", "circle")]:
        entry, = engine.generate("Corner colors", encoded.getvalue(), mode="stamps", version=4, scale=unit, seed=42,
                                 eye_frame=frame, eye_ball=ball, background_color=background).results
        with Image.open(io.BytesIO(entry.image)) as image:
            code, = zxingcpp.read_barcodes(image.convert("RGB"), formats=zxingcpp.BarcodeFormat.QRCode)
            assert code.bytes == b"Corner colors"
            rgb = np.rot90(np.asarray(image.convert("RGB")), code.orientation // 90)
            for top, left, span in [(4, 4, 7), (4, 30, 7), (30, 4, 7), (28, 28, 5)]:
                eye = rgb[top * unit:(top + span) * unit, left * unit:(left + span) * unit]
                mid = len(eye) // 2
                assert np.all(eye[unit + unit // 2, mid] == 255)
                assert np.array_equal(eye[unit // 2, mid], expected) == (frame != "stamp")
                assert np.array_equal(eye[mid, mid], expected) == (ball != "stamp")


@pytest.mark.parametrize("field", ["eye_frame", "eye_ball"])
def test_stamp_eye_choices_use_the_mosaic_shape_catalog(engine, reference_png, field):
    for value in engine.styles(field):
        if value == "follow-body":
            with pytest.raises(OpenQRError, match="style"):
                engine.generate("Stamps", reference_png, mode="stamps", version=6, **{field: value})
        else:
            entry, = engine.generate("Stamps", reference_png, mode="stamps", version=6, scale=9, seed=42,
                                     stamp_center=False, **{field: value}).results
            decode_frames(entry.image, entry.payload)


@pytest.mark.parametrize("frame, ball", [("dots", "stamp"), ("leaf", "diamond"), ("scalloped", "cross"), ("rounded-dots", "diamond")])
@pytest.mark.parametrize("centered", [True, False])
def test_decorative_stamp_eyes_scan_at_gallery_size(engine, frame, ball, centered):
    source = Image.new("RGBA", (512, 512))
    draw = ImageDraw.Draw(source)
    draw.ellipse((208, 14, 319, 157), fill=(137, 77, 46))
    draw.rounded_rectangle((96, 141, 415, 495), radius=65, fill=(31, 42, 61))
    encoded = io.BytesIO()
    source.save(encoded, format="PNG")
    payload = b"https://www.example.com/portrait"
    entry, = engine.generate(payload, encoded.getvalue(), mode="stamps", version=9, scale=3, seed=42,
                             eye_frame=frame, eye_ball=ball, stamp_center=centered).results
    assert (entry.artwork_fraction > 0) == centered
    with Image.open(io.BytesIO(entry.preview)) as image:
        code, = zxingcpp.read_barcodes(image.convert("RGB"), formats=zxingcpp.BarcodeFormat.QRCode)
        assert code.bytes == payload


@pytest.mark.parametrize("alpha", [0, 255])
def test_center_stamp_keeps_the_uploaded_background_and_transparency(engine, alpha):
    source = Image.new("RGBA", (120, 120), (241, 205, 151, alpha))
    ImageDraw.Draw(source).ellipse((44, 44, 76, 76), fill=(16, 77, 183, 255))
    encoded = io.BytesIO()
    source.save(encoded, format="PNG")
    entry, = engine.generate("Keep the background", encoded.getvalue(), mode="stamps", version=5, seed=42, scale=18).results
    with Image.open(io.BytesIO(entry.image)) as image:
        center = image.width // 2
        offset = round(entry.artwork_fraction * (image.width - 8 * 18) * .3)
        assert image.getpixel((center, center))[:3] == (16, 77, 183)
        assert image.getpixel((center + offset, center))[:3] == ((241, 205, 151) if alpha else (16, 77, 183))
    decode_frames(entry.image, entry.payload)


@pytest.mark.parametrize("landscape", [False, True])
def test_center_stamp_fits_the_visible_outline_across_an_alignment_pattern(engine, landscape):
    source = Image.new("RGBA", (512, 512))
    draw = ImageDraw.Draw(source)
    color = (245, 169, 56)
    draw.rectangle((176, 18, 215, 127), fill=color)
    draw.rectangle((96, 128, 295, 417), fill=color)
    if landscape:
        source = source.transpose(Image.Transpose.ROTATE_90)
    encoded = io.BytesIO()
    source.save(encoded, format="PNG")
    unit = 12
    entry, = engine.generate("https://www.example.com/portrait", encoded.getvalue(), mode="stamps",
                             version=9, seed=42, scale=unit).results
    decode_frames(entry.image, entry.payload)
    with Image.open(io.BytesIO(entry.image)) as image:
        rgb = np.asarray(image.convert("RGB"))
        if landscape:
            rgb = np.rot90(rgb, -1)
        y, x = np.where(np.all(rgb == color, axis=2))
        left, top = x.min(), y.min()
        width, height = x.max() - left + 1, y.max() - top + 1
        assert abs(2 * left + width - image.width) <= 2
        assert abs(2 * top + height - image.height) <= 2
        assert abs(height - 2 * width) <= 3
        assert abs(height - entry.artwork_fraction * (image.height - 8 * unit)) <= 3
        assert height > (image.height - 8 * unit) * .4
        shoulders = rgb[top:top + height // 4, left:left + width]
        assert np.any(shoulders[:, :width // 3] < 120)
        assert np.any(shoulders[:, -width // 3:] < 120)


@pytest.mark.parametrize("width,height", [(56, 480), (480, 56), (72, 192)])
def test_clean_center_tracks_the_selected_crop_even_across_timing_patterns(engine, width, height):
    source = Image.new("RGBA", (512, 512))
    color = (243, 139, 65)
    ImageDraw.Draw(source).rectangle((12, 16, 11 + width, 15 + height), fill=color)
    encoded = io.BytesIO()
    source.save(encoded, format="PNG")
    unit = 12
    entry, = engine.generate("Tall or wide", encoded.getvalue(), mode="stamps", version=12,
                             seed=42, scale=unit).results
    assert entry.artwork_fraction == pytest.approx(max(width, height) / 512)
    decode_frames(entry.image, entry.payload)
    decode_frames(entry.preview, entry.payload)
    with Image.open(io.BytesIO(entry.image)) as image:
        rgb = np.asarray(image.convert("RGB"))
        extent = image.width - 8 * unit
        y, x = np.where(np.all(rgb == color, axis=2))
        assert abs(x.min() + x.max() + 1 - image.width) <= 2
        assert abs(y.min() + y.max() + 1 - image.height) <= 2
        assert abs(x.max() - x.min() + 1 - extent * width / 512) <= 3
        assert abs(y.max() - y.min() + 1 - extent * height / 512) <= 3
        assert np.all(rgb[y.min():y.max() + 1, x.min():x.max() + 1] == color)


@pytest.mark.parametrize("size", [(240, 75), (75, 240)])
def test_long_stamps_keep_their_proportions_and_scannable_corners(engine, size):
    color = (35, 145, 205)
    source = Image.new("RGB", size, color)
    ImageDraw.Draw(source).ellipse((0, 0, 74, 74), fill=(254, 183, 25))
    encoded = io.BytesIO()
    source.save(encoded, format="PNG")
    for centered in (True, False):
        entry, = engine.generate("https://openqr.my/hello", encoded.getvalue(), mode="stamps", version=4, scale=18,
                                 seed=42, stamp_center=centered).results
        decode_frames(entry.image, entry.payload)
        decode_frames(entry.preview, entry.payload)
        if centered:
            with Image.open(io.BytesIO(entry.image)) as image:
                rgb = np.asarray(image.convert("RGB"))
                y, x = np.where(np.all(rgb == color, axis=2))
                width, height = x.max() - x.min() + 1, y.max() - y.min() + 1
                assert width / height == pytest.approx(size[0] / size[1], rel=.04)


def test_required_center_never_falls_back_to_a_plain_layout(engine, reference_png):
    options = dict(mode="stamps", version=1, seed=42, error_correction="L", recovery_margin=2)
    centered, = engine.generate("QR", reference_png, **options).results
    assert centered.artwork_fraction > 0
    assert centered.block_errors[0] + options["recovery_margin"] <= centered.block_capacities[0]
    decode_frames(centered.image, centered.payload)

    payload = "https://a.co"
    with pytest.raises(OpenQRError, match="center"):
        engine.generate(payload, reference_png, **options)
    entry, = engine.generate(payload, reference_png, **options, stamp_center=False).results
    assert entry.artwork_fraction == 0
    decode_frames(entry.image, entry.payload)


def test_stamp_eyes_report_invisible_colors_without_recoloring_the_logo(engine, reference_png):
    with pytest.raises(OpenQRError, match="too light"):
        engine.generate("Stamps", reference_png, mode="stamps", version=4, eye_frame="rounded", background_color="#fff")
    white = io.BytesIO()
    Image.new("RGB", (32, 32), "white").save(white, format="PNG")
    with pytest.raises(OpenQRError, match="too light"):
        engine.generate("Stamps", white.getvalue(), mode="stamps", version=4, eye_ball="circle")
    entry, = engine.generate("Stamps", white.getvalue(), mode="stamps", version=4, seed=42).results
    decode_frames(entry.image, entry.payload)


@pytest.mark.parametrize("centered", [True, False])
def test_stamp_seed_replays_the_verified_layout_after_retries(engine, centered):
    portrait = Image.new("RGB", (301, 511), "black")
    drawing = ImageDraw.Draw(portrait)
    drawing.ellipse((70, 30, 227, 211), fill=(252, 202, 182))
    drawing.polygon([(80, 230), (215, 230), (286, 499), (10, 499)], fill=(20, 15, 17))
    encoded = io.BytesIO()
    portrait.save(encoded, format="PNG")
    payload = "https://openqr.my/hello"
    options = dict(mode="stamps", version=7, scale=12, stamp_center=centered)
    batch = engine.generate(payload, encoded.getvalue(), seed=42, **options)
    entry, = batch.results
    replay, = engine.generate(payload, batch.reference_input, seed=entry.seed, **options).results
    assert replay.image == entry.image and replay.preview == entry.preview
    decode_frames(entry.preview, entry.payload)


def test_rotated_stamp_preview_keeps_the_payload(engine):
    source = (Path(__file__).parent / "fixtures" / "lego.ico").read_bytes()
    entry, = engine.generate("https://openqr.my/hello", source, mode="stamps",
                             version=7, scale=12, seed=14301676).results
    decode_frames(entry.image, entry.payload)
    decode_frames(entry.preview, entry.payload)


def test_small_stamp_uses_the_visible_pixels_of_a_padded_icon(engine):
    icon = Image.new("RGBA", (6, 5))
    color = (20, 50, 90)
    ImageDraw.Draw(icon).rectangle((0, 0, 2, 2), fill=color)
    encoded = io.BytesIO()
    icon.save(encoded, format="PNG")
    options = dict(mode="stamps", eye_frame="rounded", version=4, seed=42)
    batch = engine.generate("My stamp", encoded.getvalue(), scale=3, stamp_center=False, **options)
    entry, = batch.results
    decode_frames(entry.preview, entry.payload)
    with Image.open(io.BytesIO(batch.reference_input)) as normalized:
        alpha = normalized.getchannel("A")
        left, top, right, bottom = alpha.getbbox()
        assert abs((right - left) - (bottom - top)) <= 1
        assert alpha.crop((left, top, right, bottom)).getextrema() == (255, 255)
    centered, = engine.generate("My stamp", batch.reference_input, scale=18, **options).results
    decode_frames(centered.image, entry.payload)
    with Image.open(io.BytesIO(centered.image)) as image:
        assert image.getpixel((image.width // 2, image.height // 2))[:3] == color


def test_stamps_without_a_center_trace_the_mosaic_target(engine):
    source = Image.new("RGBA", (256, 256))
    drawing = ImageDraw.Draw(source)
    drawing.ellipse((98, 20, 157, 79), fill=(34, 66, 81))
    drawing.polygon([(128, 74), (40, 215), (215, 215)], fill=(34, 66, 81))
    encoded = io.BytesIO()
    source.save(encoded, format="PNG")
    options = dict(version=10, seed=42, scale=12)
    entry, = engine.generate("Portrait", encoded.getvalue(), mode="stamps", stamp_center=False, **options).results
    decode_frames(entry.image, entry.payload)
    assert sum(entry.block_errors) == entry.changed_codewords > 0
    assert all(used <= capacity - 2 for used, capacity in zip(entry.block_errors, entry.block_capacities, strict=True))
    with Image.open(io.BytesIO(entry.target_preview)) as preview, Image.open(io.BytesIO(entry.image)) as image:
        target = np.asarray(preview.convert("L")) < 128
        unit = options["scale"]
        ink = np.asarray(image.convert("L"))[4 * unit:-4 * unit, 4 * unit:-4 * unit] < 160
        coverage = ink.reshape(preview.height, unit, preview.width, unit).mean(axis=(1, 3))
        assert coverage[target].mean() > 2 * coverage[~target].mean()


def test_stamped_modules_and_eyes_use_only_the_uploaded_ink(engine):
    source = Image.new("RGBA", (128, 128))
    ImageDraw.Draw(source).ellipse((14, 14, 113, 113), fill=(0, 78, 162, 255))
    encoded = io.BytesIO()
    source.save(encoded, format="PNG")
    entry, = engine.generate("QR", encoded.getvalue(), mode="stamps", version=4, seed=42, scale=18, stamp_center=False).results
    decode_frames(entry.image, entry.payload)
    with Image.open(io.BytesIO(entry.image)) as image:
        rgb = np.asarray(image.convert("RGB"))
        ink = rgb[rgb.min(axis=2) < 200]
        assert np.all(ink[:, 2] > ink[:, 0])
        center = rgb[6 * 18:9 * 18, 6 * 18:9 * 18]
        assert np.any(np.all(center == 255, axis=2))
        assert center[27, 27, 0] < 100


@pytest.mark.parametrize("scale", [3, 18])
def test_hollow_stamps_scan_without_filling_the_uploaded_logo(engine, scale):
    source = Image.new("RGBA", (160, 160))
    ImageDraw.Draw(source).ellipse((0, 0, 159, 159), outline=(0, 105, 36, 255), width=26)
    encoded = io.BytesIO()
    source.save(encoded, format="PNG")
    entry, = engine.generate("QR", encoded.getvalue(), mode="stamps", version=4, seed=42, scale=scale).results
    decode_frames(entry.image, entry.payload)
    assert entry.artwork_fraction > 0
    with Image.open(io.BytesIO(entry.image)) as image:
        assert image.getpixel((image.width // 2, image.height // 2))[:3] == (255, 255, 255)
        rgb = np.asarray(image.convert("RGB"))
        ink = rgb[rgb.min(axis=2) < 200]
        assert np.all(ink[:, 1] > ink[:, 0])


def test_stamps_with_a_light_background_decode_with_local_thresholds(engine):
    source = (Path(__file__).parent / "fixtures" / "playstation.jpg").read_bytes()
    payload = b"https://openqr.my/hello"
    entry, = engine.generate(payload, source, mode="stamps", version=3, seed=2577603051, scale=12).results
    with Image.open(io.BytesIO(entry.image)) as image:
        codes = zxingcpp.read_barcodes(image.convert("RGB"), formats=zxingcpp.BarcodeFormat.QRCode)
        assert any(code.bytes == payload for code in codes)


def test_stamps_require_still_artwork(engine):
    with pytest.raises(OpenQRError, match="reference image"):
        engine.generate("QR", mode="stamps")
    transparent = io.BytesIO()
    Image.new("RGBA", (32, 32)).save(transparent, format="PNG")
    with pytest.raises(OpenQRError, match="visible"):
        engine.generate("QR", transparent.getvalue(), mode="stamps")
    animated = (Path(__file__).parent / "fixtures" / "composition.gif").read_bytes()
    with pytest.raises(OpenQRError, match="picture mode"):
        engine.generate("QR", animated, mode="stamps")


def test_picture_uses_beaded_frames_and_linked_dots_by_default(engine, reference_png):
    payload = b"https://example.com/photo"
    options = dict(mode="picture", version=4, scale=12, seed=42)
    default, = engine.generate(payload, reference_png, **options).results
    explicit, = engine.generate(payload, reference_png, eye_frame="dots", eye_ball="small-dots", **options).results
    assert explicit == default
    decode_frames(default.image, payload)
    decode_frames(default.preview, payload)
    for field in ("eye_frame", "eye_ball"):
        for invalid in ("stamp", "follow-body"):
            with pytest.raises(OpenQRError, match="eye"):
                engine.generate(payload, reference_png, **options, **{field: invalid})


@pytest.mark.parametrize("scale", [3, 12])
def test_beaded_picture_eyes_scan_with_a_dense_version_three_url(engine, scale):
    source = (Path(__file__).parent / "fixtures" / "playstation.jpg").read_bytes()
    payload = b"https://www.example.com/watch?v=Km75CPnnrQn"
    entry, = engine.generate(payload, source, mode="picture", version=3, scale=scale, seed=42).results
    decode_frames(entry.image, payload)
    decode_frames(entry.preview, payload)


def test_small_picture_preview_keeps_alignment_patterns_readable_over_artwork(engine, reference_png):
    payload = b"https://www.example.com/watch?v=Km75CPnnrQn"
    entry, = engine.generate(payload, reference_png, mode="picture", version=7, scale=3, seed=42,
                             eye_frame="rounded-top-left", eye_ball="circle").results
    decode_frames(entry.preview, payload)


@pytest.mark.parametrize("version,scale", [(1, 12), (3, 12), (9, 3), (40, 3)])
def test_picture_without_artwork_keeps_vector_eyes_and_verified_previews(engine, version, scale):
    payload = b"QR"
    options = dict(mode="picture", version=version, scale=scale, seed=42)
    default, = engine.generate(payload, **options).results
    custom, = engine.generate(payload, eye_frame="rounded", eye_ball="circle", **options).results
    assert default.image != custom.image
    assert vector_geometry_digest(default.svg) != vector_geometry_digest(custom.svg)
    for entry in (default, custom):
        decode_frames(entry.image, payload)
        decode_frames(entry.preview, payload)
        with Image.open(io.BytesIO(entry.image)) as image:
            center = image.convert("RGB").getpixel((15 * scale // 2, 15 * scale // 2))
        assert 0 < center[0] < 255 and center[0] == center[1] == center[2]
        assert f"#{bytes(center).hex()}" in {node.get("fill") for node in ET.fromstring(entry.svg)}


def test_monochrome_picture_keeps_black_eyes_and_grayscale_artwork(engine, reference_png):
    payload = b"QR"
    entry, = engine.generate(payload, reference_png, mode="picture", version=9, scale=12, seed=42,
                             eye_frame="square", eye_ball="circle", color=False).results
    decode_frames(entry.image, payload)
    with Image.open(io.BytesIO(entry.image)) as image:
        rgb = np.asarray(image.convert("RGB"))
    assert not np.ptp(rgb, axis=2).any()
    assert not rgb[54, 54].any()
    assert not rgb[90, 90].any()
    assert (rgb[66, 66] == 255).all()
    assert 0 < rgb[354, 354, 0] < 255


@pytest.mark.parametrize("field", ["eye_frame", "eye_ball"])
def test_picture_shapes_change_only_the_selected_eye_part(engine, reference_png, field):
    payload = b"Picture"
    scale = 12
    options = dict(mode="picture", version=9, scale=scale, seed=42, eye_frame="square", eye_ball="square")
    images = []
    for shape in ("square", "circle"):
        entry, = engine.generate(payload, reference_png, **{**options, field: shape}).results
        decode_frames(entry.image, payload)
        with Image.open(io.BytesIO(entry.image)) as image:
            images.append(np.asarray(image.convert("RGB")))
    changed = np.any(images[0] != images[1], axis=2)
    finders = [(0, 0, 7), (46, 0, 7), (0, 46, 7)]
    alignments = [(24, 4, 5), (4, 24, 5), (24, 24, 5), (44, 24, 5), (24, 44, 5), (44, 44, 5)]
    for x, y, side in finders + alignments:
        eye = changed[(y + 4) * scale:(y + 4 + side) * scale, (x + 4) * scale:(x + 4 + side) * scale]
        center = np.zeros_like(eye)
        inset = 2 * scale - 1
        center[inset:-inset, inset:-inset] = True
        assert eye[center].any() == (field == "eye_ball")
        assert eye[~center].any() == (field == "eye_frame")
        eye[:] = False
    assert not changed.any()


@pytest.mark.parametrize("background", ["transparent", "#253058"])
def test_picture_eyes_follow_local_artwork_and_leave_clear_areas_neutral(engine, background):
    source = Image.new("RGBA", (512, 512))
    source.paste((182, 44, 36, 255), (0, 0, 256, 128))
    source.paste((35, 150, 45, 255), (256, 0, 512, 128))
    source.paste((55, 72, 182, 255), (384, 384, 512, 512))
    data = io.BytesIO()
    source.save(data, format="PNG")
    payload = b"Picture"
    scale = 12
    entry, = engine.generate(payload, data.getvalue(), mode="picture", version=9, scale=scale,
                             seed=42, background_color=background).results
    decode_frames(entry.image, payload)
    with Image.open(io.BytesIO(entry.image)) as image:
        modules = np.asarray(image.convert("RGB"))[4 * scale + scale // 2:-4 * scale:scale, 4 * scale + scale // 2:-4 * scale:scale]
    for y, x, channel in [(0, 0, 0), (0, 46, 1), (44, 44, 2)]:
        offset = 2 if y == 44 else 3
        for pixel in (modules[y, x], modules[y + offset, x + offset]):
            assert np.argmax(pixel) == channel and np.ptp(pixel) > 30
    for x, edge, channel in [(25, 24, 0), (27, 28, 1)]:
        inside = modules[6, x]
        assert np.argmax(inside) == channel and np.ptp(inside) > 30
        assert inside.mean() > modules[6, edge].mean()
    assert (modules[1, 1] == 255).all()
    assert (modules[25, 25] == 255).all()
    neutral = modules[49, 3]
    np.testing.assert_array_equal(neutral, [166, 166, 166])
    np.testing.assert_array_equal(modules[46, 0], neutral)
    np.testing.assert_array_equal(modules[26, 26], neutral)


def test_animated_picture_eyes_track_each_frame_and_keep_timing(engine):
    frames = []
    for color in ((180, 50, 40), (35, 60, 170)):
        frame = Image.new("RGB", (128, 128), "white")
        frame.paste(color, (0, 0, 40, 40))
        frame.paste(color, (48, 48, 80, 80))
        frames.append(frame)
    data = io.BytesIO()
    frames[0].save(data, format="GIF", save_all=True, append_images=frames[1:], duration=[90, 170], loop=3)
    payload = b"Animation"
    entry, = engine.generate(payload, data.getvalue(), mode="picture", version=8, scale=12, seed=42,
                             eye_frame="rounded", eye_ball="circle").results
    assert entry.verified_frames == entry.total_frames == 2
    for encoded in (entry.image, entry.preview):
        assert decode_frames(encoded, payload) == ([90, 170], 3)
        with Image.open(io.BytesIO(encoded)) as image:
            finder_center = int(7.5 * image.width / 57)
            alignment_gap = int(27.5 * image.width / 57)
            for frame, channel in zip(ImageSequence.Iterator(image), (0, 2), strict=True):
                pixels = frame.convert("RGB")
                for position in (finder_center, alignment_gap):
                    rgb = pixels.getpixel((position, position))
                    assert np.argmax(rgb) == channel and max(rgb) - min(rgb) > 30


@pytest.mark.parametrize("image_format", ["PNG", "JPEG", "WEBP"])
def test_still_picture_mode_decodes_common_input_formats(engine, reference_png, image_format):
    output = io.BytesIO()
    with Image.open(io.BytesIO(reference_png)) as image:
        image.convert("RGB").save(output, format=image_format)
    entry = engine.generate("https://example.com/photo#details", output.getvalue(), mode="picture", version=8, scale=6, seed=12).results[0]
    plain = engine.generate(entry.payload, mode="picture", version=8, scale=6, seed=12).results[0]
    assert entry.image != plain.image
    assert entry.svg is None
    assert entry.target_preview is None
    assert entry.changed_codewords == 0
    assert entry.verified_frames == entry.total_frames == 1
    decode_frames(entry.image, entry.payload)


@pytest.mark.parametrize("image_format", ["GIF", "PNG", "WEBP"])
def test_animated_picture_preserves_timing_loop_and_every_verified_frame(engine, image_format):
    frames = []
    for bounds in ((12, 12, 52, 52), (30, 12, 70, 52)):
        image = Image.new("RGBA", (84, 64), (255, 255, 255, 0))
        ImageDraw.Draw(image).ellipse(bounds, fill=(25, 45, 60, 255))
        frames.append(image)
    source = io.BytesIO()
    frames[0].save(source, format=image_format, save_all=True, append_images=frames[1:], duration=[90, 170], loop=3, disposal=2)
    background = io.BytesIO()
    Image.new("RGB", (180, 100), (220, 235, 245)).save(background, format="PNG")
    batch = engine.generate("https://example.com/animation", source.getvalue(), mode="picture", version=8, scale=6, seed=42, background_color="#000000", background_image=background.getvalue())
    entry = batch.results[0]
    assert entry.image_format == "GIF"
    assert entry.verified_frames == entry.total_frames == 2
    assert decode_frames(entry.image, entry.payload) == ([90, 170], 3)
    with Image.open(io.BytesIO(batch.reference_input)) as reusable:
        assert reusable.n_frames == 2


def test_apng_default_image_survives_the_complete_public_picture_pipeline(engine):
    source = (Path(__file__).parent / "fixtures" / "poster.apng").read_bytes()
    batch = engine.generate("QR", source, mode="picture", version=8, scale=6, seed=42)
    entry = batch.results[0]
    assert entry.verified_frames == entry.total_frames == 4
    assert decode_frames(entry.image, entry.payload) == ([100, 90, 170, 230], 3)
    with Image.open(io.BytesIO(batch.reference_input)) as reusable:
        assert reusable.n_frames == 4


def test_animated_background_is_rejected_by_the_public_image_contract(engine, reference_png):
    background = (Path(__file__).parent / "fixtures" / "poster.apng").read_bytes()
    with pytest.raises(OpenQRError) as failure:
        engine.generate("QR", reference_png, background_image=background, version=8, scale=3, seed=42)
    assert failure.value.status == 2


def test_replay_is_deterministic_and_reusable_reference_avoids_double_enhancement(engine, reference_png):
    options = dict(version=8, scale=6, seed=0xffffffff, color=False, contrast=1.3, brightness=0.8)
    first = engine.generate("https://example.com/replay", reference_png, **options)
    second = engine.generate("https://example.com/replay", reference_png, **options)
    reused = engine.generate("https://example.com/replay", first.reference_input, **options)
    assert first.seed == second.seed == reused.seed == 0xffffffff
    assert first.results == second.results == reused.results


def test_url_variation_reports_actual_encoded_payload_and_retains_original(engine):
    payload = b"https://example.com/path?x=1"
    batch = engine.generate(payload, version=8, scale=6, seed=42, vary_url=True)
    entry = batch.results[0]
    assert batch.payload == payload
    assert entry.payload.startswith(payload + b"#")
    assert entry.payload != payload
    decode_frames(entry.image, entry.payload)


@pytest.mark.parametrize("payload", [
    "lego.com", "www.lego.com/catalog?item=42", "example.com:8443/path",
    "example.com/?next=https://other.example/path", "example.com/a%20b?x=%25",
    "HTTP://EXAMPLE.COM:08080/a?b=c", "https://sub.example.co.uk./",
    "\u4f8b\u5b50.test/\u76ee\u5f55?\u540d\u79f0=\u503c", "xn--fsqu00a.test", "https://example.\u4e2d\u56fd/",
    "http://127.0.0.1:8080/path", "http://[::1]:8080/path", "http://localhost:8080/path",
    "http://intranet/status", "localhost:8080/path", "app.localhost/path",
])
def test_url_variation_accepts_existing_valid_website_forms(engine, payload):
    original = payload.encode("utf-8")
    entry = engine.generate(original, version=8, scale=3, seed=42, vary_url=True).results[0]
    assert entry.payload.startswith(original + b"#")


@pytest.mark.parametrize("payload", [
    "ordinary text", "ordinary", "person@example.com", "Contact: person@example.com", "1.2", "1.2.3", "v1.2.3", "127.0.0.1", "[::1]",
    "ftp://example.com", "file:///tmp/image.png", "mailto:person@example.com", "javascript:alert(1)", "https:example.com", "//example.com", "https://",
    "https://user:password@example.com", "https://@example.com", "example.com@another.example", " example.com", "example.com ", "https://example.com/a b",
    "https://example.com/\nnext", "https://example.com/\x00next", "https://example.com/\x80next", "https://exam\u200bple.com", "https://example.com/\\another.example",
    'https://example.com/"quoted"', "https://example.com/<tag>", "https://example.com/%ZZ", "https://example.com/%2", "https://example.com:",
    "https://example.com:0", "https://example.com:65536", "https://example.com:-1", "https://example.com:abc", "https://[::1]junk", "https://[::1]:abc", "https://[::gg]",
    "https://1234", "https://127.1", "https://-example.com", "https://example-.com", "https://under_score.example.com", "https://example..com", "https://example.com..",
    "https://xn--a.com", "https://" + "a" * 64 + ".com", "https://" + ".".join(["a" * 63] * 4) + ".com", "https://example.com/keep#original",
])
def test_url_variation_preserves_plain_text_and_malformed_website_forms(engine, payload):
    original = payload.encode("utf-8")
    entry = engine.generate(original, version=20 if len(original) > 100 else 8, scale=3, seed=42, vary_url=True).results[0]
    assert entry.payload == original


@pytest.mark.parametrize("reference", [b"", b"invalid image", b"\x89PNG\r\n\x1a\n", b"GIF89a\xff\xff\xff\xff\x00\x00\x00"])
def test_malformed_inputs_fail_without_poisoning_later_requests(engine, reference):
    with pytest.raises(OpenQRError) as failure:
        engine.generate("QR", reference, version=3, seed=42)
    assert failure.value.status == (1 if reference == b"" else 2)
    assert engine.generate("QR", version=3, scale=3, seed=42).results[0].payload == b"QR"


@pytest.mark.parametrize("options", [{"scale": 4}, {"contrast": float("nan")}, {"brightness": 0}, {"body_shape": "missing"}, {"eye_frame": "missing"}, {"eye_ball": "missing"}, {"background_color": 0x12345680}])
def test_invalid_options_are_rejected_by_the_shared_native_contract(engine, options):
    with pytest.raises(OpenQRError):
        engine.generate("QR", version=3, **options)


@pytest.mark.parametrize("correction", ["L", "M", "Q", "H"])
def test_requested_error_correction_is_used_without_boosting(engine, correction):
    entry = engine.generate("QR", version=3, scale=3, seed=42, error_correction=correction).results[0]
    assert entry.error_correction == correction
    assert entry.payload == b"QR"
    decode_frames(entry.image, entry.payload)


@pytest.mark.parametrize("correction", ["", "A", "low", False, 3, b"L"])
def test_invalid_error_correction_is_rejected(engine, correction):
    with pytest.raises(ValueError, match="error_correction"):
        engine.generate("QR", version=3, scale=3, error_correction=correction)


def test_omitted_and_automatic_error_correction_match(engine):
    implicit = engine.generate("QR", version=3, scale=3, seed=42)
    automatic = engine.generate("QR", version=3, scale=3, seed=42, error_correction=None)
    assert automatic == implicit


def test_result_memory_is_owned_by_python_and_engine_calls_are_concurrent(engine):
    requests = [(f"concurrent-{index}".encode(), index) for index in range(8)]
    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = [executor.submit(engine.generate, payload, version=3, scale=3, seed=seed) for payload, seed in requests]
        batches = [future.result() for future in futures]
    for (payload, seed), batch in zip(requests, batches):
        assert batch.seed == seed
        assert batch.results[0].payload == payload
        decode_frames(batch.results[0].image, payload)


def test_batch_reports_overflowed_versions_without_losing_successes(engine):
    payload = "literal text " * 30
    batch = engine.generate(payload, seed=42, scale=3)
    successful = {entry.version for entry in batch.results}
    skipped = {entry.version for entry in batch.skipped}
    assert successful and skipped
    assert successful.isdisjoint(skipped)
    assert successful | skipped == set(range(1, 41))
    assert all(entry.reason for entry in batch.skipped)
    decode_frames(batch.results[-1].image, payload.encode())


def test_batch_reports_unreadable_designs_without_losing_verified_versions(engine):
    batch = engine.generate("https://openqr.my", seed=42, scale=3, body_shape="classy", eye_frame="scalloped", eye_ball="cross")
    successful = {entry.version for entry in batch.results}
    skipped = {entry.version for entry in batch.skipped}
    assert successful and skipped
    assert successful.isdisjoint(skipped)
    assert successful | skipped == set(range(1, 41))
    assert all(re.fullmatch(r"No verified layout was found after \d+ attempts with the selected design\.", entry.reason) for entry in batch.skipped)
    for entry in batch.results:
        assert entry.verified_frames == entry.total_frames == 1
        decode_frames(entry.image, entry.payload)
