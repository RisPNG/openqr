#pragma once

#include "planner.hpp"

#include <memory>
#include <span>
#include <string>
#include <string_view>

namespace openqr {

struct Style {
    std::string_view id;
    std::string_view label;
};

class MosaicScene {
public:
    MosaicScene(const MosaicDesign& design, int scale = 12,
                std::string_view body_shape = "rounded",
                std::string_view eye_frame = "rounded-dots",
                std::string_view eye_ball = "dots");
    MosaicScene(const QrCode& qr, int scale, std::string_view body_shape, std::string_view eye_frame,
                std::string_view eye_ball, std::span<const std::uint8_t> ink);
    ~MosaicScene();
    Image rasterize() const;
    std::string svg() const;

private:
    struct Geometry;
    std::unique_ptr<Geometry> geometry_;
};

class PictureRenderer {
public:
    PictureRenderer(const Animation& artwork, const Animation* foreground, int size, int scale,
                    std::string_view frame, std::string_view ball);
    Image render(const QrCode& qr, std::size_t frame, std::span<const std::uint8_t> colors) const;

private:
    int scale_;
    std::vector<Image> frames_;
    std::array<std::vector<std::uint8_t>, 2> eyes_;
};

class StampRenderer {
public:
    StampRenderer(const Image& reference, int scale, std::string_view frame, std::string_view ball,
                  const std::array<std::uint8_t, 3>& color);
    ~StampRenderer();
    Image render(const QrCode& qr, const StampDesign& design, const StampCenter& center, unsigned attempt) const;
    const StampReference profile;

private:
    struct Artwork;
    std::unique_ptr<Artwork> artwork_;
};

std::span<const Style> body_styles();
std::span<const Style> eye_frame_styles();
std::span<const Style> eye_ball_styles();
std::string render_style_preview(std::string_view category, std::string_view key);

}
