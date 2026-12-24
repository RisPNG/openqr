defmodule OpenQR.EngineTest do
  use ExUnit.Case, async: true

  @reference Base.decode64!(
               "iVBORw0KGgoAAAANSUhEUgAAAAYAAAAFCAYAAABmWJ3mAAAAHklEQVR4nGMUMYr6zwAFb84tY4SxmWAMdIBTgnQAAM/bBAZ/BQtiAAAAAElFTkSuQmCC"
             )

  test "renders the selected picture eyes and verifies the preview and download" do
    options = [mode: :picture, reference: @reference, version: 8, seed: 42]
    assert {:ok, %{results: [default]}} = OpenQR.Engine.generate("Picture", options)

    assert {:ok, %{results: [^default]}} =
             OpenQR.Engine.generate(
               "Picture",
               options ++ [eye_frame: "dots", eye_ball: "small-dots"]
             )

    assert {:ok, %{results: [custom]}} =
             OpenQR.Engine.generate(
               "Picture",
               options ++ [eye_frame: "rounded", eye_ball: "circle"]
             )

    assert custom.mode == :picture
    assert custom.image != default.image
    assert custom.preview != default.preview

    for image <- [custom.image, custom.preview] do
      assert {:ok, %{verified: true}} = OpenQR.Engine.inspect_image(image, "Picture")
    end
  end

  test "renders and verifies a still reference as stamps" do
    options = [mode: :stamps, reference: @reference, version: 5, seed: 0]
    assert {:ok, %{results: [entry]}} = OpenQR.Engine.generate("Stamps", options)
    assert entry.mode == :stamps
    assert entry.format == :png
    assert entry.artwork_fraction > 0
    assert {:ok, %{verified: true}} = OpenQR.Engine.inspect_image(entry.image, "Stamps")

    assert {:ok, %{results: [plain]}} =
             OpenQR.Engine.generate(
               "Stamps",
               options ++ [stamp_center: false, eye_frame: "leaf", eye_ball: "circle"]
             )

    assert plain.artwork_fraction == 0
    assert byte_size(plain.target_preview) > 0
    assert plain.image != entry.image
    assert {:ok, %{verified: true}} = OpenQR.Engine.inspect_image(plain.image, "Stamps")
    assert {:error, _} = OpenQR.Engine.generate("Stamps", mode: :stamps)
  end

  test "generates literal payload bytes through the native engine" do
    payload = "  OpenQR\0\n"

    assert {:ok, %{results: [entry], seed: 42}} =
             OpenQR.Engine.generate(payload, version: 3, seed: 42)

    assert entry.payload == payload
    assert entry.verified_frames == entry.total_frames
    assert entry.image =~ <<137, 80, 78, 71>>
    assert entry.error_correction in ["H", "Q", "M", "L"]
    assert entry.svg =~ "<svg"
  end

  test "passes artwork and returns correction-budget metadata" do
    assert {:ok, %{results: [entry], reference_input: reusable}} =
             OpenQR.Engine.generate("https://example.com",
               reference: @reference,
               version: 8,
               seed: 42,
               color: false
             )

    assert byte_size(reusable) > 0
    assert length(entry.block_errors) == length(entry.block_capacities)

    assert Enum.all?(Enum.zip(entry.block_errors, entry.block_capacities), fn {errors, capacity} ->
             errors <= capacity - 2
           end)
  end

  test "returns native validation failures as errors" do
    assert {:error, reason} = OpenQR.Engine.generate("QR", scale: 4)
    assert reason =~ "Scale"
  end

  test "inspects exact RGBA pixels and verifies literal payload bytes" do
    payload = "  OpenQR\0\n"

    assert {:ok, %{results: [entry]}} =
             OpenQR.Engine.generate(payload, version: 3, scale: 3, seed: 42)

    assert {:ok, %{pixels: pixels, width: 111, height: 111, verified: true}} =
             OpenQR.Engine.inspect_image(entry.image, payload)

    assert byte_size(pixels) == 111 * 111 * 4
    assert <<255, 255, 255, 255, _::binary>> = pixels

    assert {:ok, %{pixels: ^pixels, width: 111, height: 111, verified: false}} =
             OpenQR.Engine.inspect_image(entry.image, "  OpenQR\0 ")
  end

  test "returns image inspection failures as errors" do
    assert {:error, reason} = OpenQR.Engine.inspect_image("invalid image", "QR")
    assert is_binary(reason) and reason != ""

    assert_raise ArgumentError, fn -> OpenQR.Engine.inspect_image(nil, "QR") end
  end

  test "uses the selected error correction level without boosting" do
    for correction <- ~w(L M Q H) do
      assert {:ok, %{results: [entry]}} =
               OpenQR.Engine.generate("ECC",
                 version: 3,
                 scale: 3,
                 seed: 0,
                 error_correction: correction
               )

      assert entry.error_correction == correction
      assert entry.seed == 0
      assert entry.verified_frames == entry.total_frames
    end
  end

  test "does not change correction level when the chosen version cannot fit" do
    assert {:error, reason} =
             OpenQR.Engine.generate("abcdefghijklmnopq",
               version: 1,
               scale: 3,
               seed: 42,
               error_correction: "H"
             )

    assert reason =~ "selected error correction level"

    assert_raise ArgumentError, fn ->
      OpenQR.Engine.generate("ECC", error_correction: "invalid")
    end
  end

  test "exposes native styles and previews" do
    assert map_size(OpenQR.Engine.styles(:body)) == 22
    assert OpenQR.Engine.styles(:eye_frame)["follow-body"] == "Follow body"
    assert OpenQR.Engine.styles(:eye_ball)["follow-body"] == "Follow body"
    assert {:ok, svg} = OpenQR.Engine.style_preview(:eye_frame, "rounded")
    assert svg =~ "<svg"
    assert {:error, _} = OpenQR.Engine.style_preview(:body, "missing")
  end

  test "inherits the body shape for finder modules" do
    assert {:ok, %{results: [entry]}} =
             OpenQR.Engine.generate("https://openqr.my",
               version: 3,
               scale: 3,
               seed: 42,
               body_shape: "circle",
               eye_frame: "follow-body",
               eye_ball: "follow-body"
             )

    assert entry.verified_frames == entry.total_frames
    assert entry.svg =~ "<ellipse"
    assert {:ok, _} = OpenQR.Engine.style_preview(:eye_frame, "follow-body")
    assert {:ok, _} = OpenQR.Engine.style_preview(:eye_ball, "follow-body")
  end
end
