#include "render.hpp"

#include <blend2d/blend2d.h>

#include <algorithm>
#include <array>
#include <cmath>
#include <iomanip>
#include <locale>
#include <map>
#include <new>
#include <numbers>
#include <sstream>
#include <stdexcept>
#include <tuple>
#include <utility>

namespace openqr {
namespace {

constexpr Style bodies[] = {
    {"square", "Square"}, {"rounded", "Rounded dots"}, {"circle", "Circle"},
    {"small-dots", "Small dots"}, {"random-dots", "Variable dots"},
    {"diamond", "Diamond"}, {"horizontal", "Horizontal"}, {"vertical", "Vertical"},
    {"connected-rounded", "Connected rounded"}, {"mosaic", "Mosaic"},
    {"classy", "Classy corner"}, {"leaf", "Leaf"}, {"teardrop", "Teardrop"},
    {"cut-corners", "Cut corners"}, {"kite", "Kite"}, {"diagonal", "Diagonal"},
    {"triangle", "Triangle"}, {"star", "Star"}, {"cross", "Cross"},
    {"inset-square", "Inset square"}, {"horizontal-bars", "Joined horizontal"},
    {"vertical-bars", "Joined vertical"}
};
constexpr Style frames[] = {
    {"follow-body", "Follow body"},
    {"rounded-dots", "Rounded modules"}, {"square", "Square"}, {"rounded", "Rounded"},
    {"circle", "Circle"}, {"rounded-top-left", "Rounded top left"},
    {"rounded-top-right", "Rounded top right"}, {"rounded-bottom-left", "Rounded bottom left"},
    {"rounded-bottom-right", "Rounded bottom right"}, {"leaf", "Leaf"},
    {"leaf-reverse", "Reverse leaf"}, {"octagon", "Octagon"}, {"dots", "Beaded"},
    {"dashed", "Dashed"}, {"slanted", "Slanted"}, {"concave", "Concave"},
    {"scalloped", "Scalloped"}
};
constexpr Style balls[] = {
    {"follow-body", "Follow body"},
    {"square", "Square"}, {"rounded", "Rounded"}, {"circle", "Circle"},
    {"dots", "Rounded dots"}, {"small-dots", "Linked dots"}, {"leaf", "Leaf"},
    {"leaf-reverse", "Reverse leaf"}, {"rounded-top-left", "Rounded top left"},
    {"rounded-bottom-right", "Rounded bottom right"}, {"octagon", "Octagon"},
    {"diamond", "Diamond"}, {"vertical-bars", "Vertical bars"},
    {"horizontal-bars", "Horizontal bars"}, {"slanted", "Slanted"},
    {"diagonal-cut", "Diagonal cut"}, {"concave", "Concave"},
    {"soft-star", "Soft star"}, {"cross", "Cross"}
};

constexpr double picture_eye_stroke = .15;

struct Part {
    enum class Kind { rectangle, ellipse, polygon } kind;
    double x = 0;
    double y = 0;
    double width = 0;
    double height = 0;
    double radius = 0;
    int corners = 15;
    std::vector<BLPoint> points;
};

struct Primitive {
    std::string_view shape;
    int column;
    int row;
    int side;
    std::array<std::uint8_t, 3> color;
    int corners;
    std::size_t geometry = 0;
    double stroke = 0;
};

struct Shape {
    int side;
    std::vector<Part> parts;
    double stroke;
};

void add_eye_frame(std::vector<Primitive>& primitives, std::string_view frame, int x, int y, int side,
                   const std::array<std::uint8_t, 3>& color) {
    if (frame == "dots" || frame == "dashed") {
        primitives.push_back({frame == "dots" ? "frame-dots" : "frame-dashed", x, y, side, color, 15});
    } else if (frame == "rounded-dots") {
        for (int row = 0; row < side; ++row)
            for (int col = 0; col < side; ++col)
                if (!row || !col || row == side - 1 || col == side - 1)
                    primitives.push_back({"rounded", x + col, y + row, 1, color, 15});
    } else {
        primitives.push_back({frame, x, y, side, color, 15});
        primitives.push_back({frame == "slanted" ? "square" : frame, x + 1, y + 1, side - 2, {255, 255, 255}, 15});
    }
}

int eye_size(const QrCode& qr, int x, int y) {
    const int index = y * qr.size + x;
    const auto role = qr.roles[index];
    if ((x && qr.roles[index - 1] == role) || (y && qr.roles[index - qr.size] == role)) return 0;
    return role == ModuleRole::finder ? 7 : 5;
}

std::array<std::vector<Primitive>, 2> eye_patterns(std::string_view frame, std::string_view ball,
                                                  const std::array<std::uint8_t, 3>& color) {
    std::array<std::vector<Primitive>, 2> patterns;
    for (int n : {5, 7}) {
        auto& eye = patterns[n == 7];
        if (frame != "stamp") add_eye_frame(eye, frame, 0, 0, n, color);
        if (frame == "dots") eye.push_back({"rounded", 1, 1, n - 2, {255, 255, 255}, 15});
        if (ball == "dots") {
            for (int y = 2; y < n - 2; ++y)
                for (int x = 2; x < n - 2; ++x)
                    eye.push_back({"rounded", x, y, 1, color, 15});
        } else if (ball != "stamp") eye.push_back({ball, 2, 2, n - 4, color, 15});
        for (auto& part : eye) {
            const bool fine = part.side == 1 || part.side == n - 2;
            part.stroke = part.shape == "frame-dots" ? 0. : fine ? .5 : 1.;
        }
    }
    return patterns;
}

std::vector<Part> shape_geometry(std::string_view shape, int side, int corners, int size) {
    std::vector<Part> parts;
    if (((shape == "circle" || shape == "small-dots" || shape == "random-dots") && side == 1) || shape == "circle") {
        double diameter = side;
        if (shape == "small-dots") diameter *= 0.65;
        else if (shape == "random-dots") diameter *= 0.65 + corners / 50.0;
        const double margin = (side - diameter) / 2;
        parts.push_back({Part::Kind::ellipse, margin, margin, diameter, diameter});
    } else if (shape == "small-dots") {
        for (int offset = 0; offset < 3; ++offset) {
            parts.push_back({Part::Kind::rectangle, 0.5, offset + 0.1, 2, 0.8});
            parts.push_back({Part::Kind::rectangle, offset + 0.1, 0.5, 0.8, 2});
        }
        for (int y = 0; y < 3; ++y)
            for (int x = 0; x < 3; ++x)
                parts.push_back({Part::Kind::ellipse, double(x), double(y), 1, 1});
    } else if (shape == "frame-dots" || shape == "frame-dashed") {
        if (shape == "frame-dashed") {
            parts.push_back({Part::Kind::rectangle, 0.25, 0.25, side - 0.5, 0.5});
            parts.push_back({Part::Kind::rectangle, 0.25, side - 0.75, side - 0.5, 0.5});
            parts.push_back({Part::Kind::rectangle, 0.25, 0.25, 0.5, side - 0.5});
            parts.push_back({Part::Kind::rectangle, side - 0.75, 0.25, 0.5, side - 0.5});
        }
        for (int y = 0; y < side; ++y) {
            for (int x = 0; x < side; ++x) {
                if (x != 0 && x != side - 1 && y != 0 && y != side - 1) continue;
                if (shape == "frame-dots")
                    parts.push_back({Part::Kind::ellipse, x * (side - 1.2) / (side - 1), y * (side - 1.2) / (side - 1), 1.2, 1.2});
                else
                    parts.push_back({Part::Kind::rectangle, x + 0.05, y + 0.05, 0.9, 0.9, 0.08});
            }
        }
    } else if ((shape == "horizontal-bars" || shape == "vertical-bars") && side == 3) {
        for (int offset = 0; offset < 3; ++offset) {
            if (shape == "horizontal-bars")
                parts.push_back({Part::Kind::rectangle, 0, offset + 0.05, 3, 0.9, 0.45});
            else
                parts.push_back({Part::Kind::rectangle, offset + 0.05, 0, 0.9, 3, 0.45});
        }
        if (shape == "horizontal-bars") parts.push_back({Part::Kind::rectangle, 1.35, 0, 0.3, 3});
        else parts.push_back({Part::Kind::rectangle, 0, 1.35, 3, 0.3});
    } else if (shape == "diamond" || shape == "cut-corners" || shape == "octagon" || shape == "kite" || shape == "diagonal" || shape == "slanted" || shape == "triangle" || shape == "star" || shape == "soft-star" || shape == "cross" || shape == "mosaic" || shape == "diagonal-cut" || shape == "concave" || shape == "scalloped") {
        Part polygon{Part::Kind::polygon};
        auto& points = polygon.points;
        if (shape == "diamond") points = {{0.5, 0}, {1, 0.5}, {0.5, 1}, {0, 0.5}};
        else if (shape == "cut-corners" || shape == "octagon") {
            const double cut = shape == "cut-corners" ? 0.2 : 0.14;
            points = {{cut, 0}, {1 - cut, 0}, {1, cut}, {1, 1 - cut}, {1 - cut, 1}, {cut, 1}, {0, 1 - cut}, {0, cut}};
        } else if (shape == "kite") points = {{0.5, 0}, {1, 0.62}, {0.5, 1}, {0, 0.62}};
        else if (shape == "diagonal" || shape == "slanted") {
            const double slant = side == 1 ? 0.22 : side >= 5 ? 0.075 : 0.1;
            points = {{slant, 0}, {1, 0}, {1 - slant, 1}, {0, 1}};
        } else if (shape == "triangle") points = {{0.5, 0}, {1, 1}, {0, 1}};
        else if (shape == "soft-star") points = {{0, 0}, {0.5, 0.18}, {1, 0}, {0.82, 0.5}, {1, 1}, {0.5, 0.82}, {0, 1}, {0.18, 0.5}};
        else if (shape == "star") {
            constexpr double inset = 0.35;
            points = {{0.5, 0}, {1 - inset, inset}, {1, 0.5}, {1 - inset, 1 - inset}, {0.5, 1}, {inset, 1 - inset}, {0, 0.5}, {inset, inset}};
        } else if (shape == "cross") {
            constexpr double inset = 0.23;
            points = {{inset, 0}, {1 - inset, 0}, {1 - inset, inset}, {1, inset}, {1, 1 - inset}, {1 - inset, 1 - inset}, {1 - inset, 1}, {inset, 1}, {inset, 1 - inset}, {0, 1 - inset}, {0, inset}, {inset, inset}};
        } else if (shape == "mosaic") {
            const double angle = (-12 + corners * 24.0 / 15) * std::numbers::pi / 180;
            const double cosine = std::cos(angle), sine = std::sin(angle);
            for (const auto point : {BLPoint{-0.4, -0.4}, BLPoint{0.4, -0.4}, BLPoint{0.4, 0.4}, BLPoint{-0.4, 0.4}})
                points.push_back({0.5 + point.x * cosine - point.y * sine, 0.5 + point.x * sine + point.y * cosine});
        } else if (shape == "diagonal-cut") points = {{0.3, 0}, {1, 0}, {1, 0.7}, {0.7, 1}, {0, 1}, {0, 0.3}};
        else if (shape == "concave") {
            const double inset = side >= 5 ? 0.015 : 0.06;
            points = {{0, 0}, {0.5, inset}, {1, 0}, {1 - inset, 0.5}, {1, 1}, {0.5, 1 - inset}, {0, 1}, {inset, 0.5}};
        } else {
            for (int edge = 0; edge < 4; ++edge) {
                for (int index = 0; index < 57; ++index) {
                    const double position = index / 56.0;
                    const double sine = std::sin(position * std::numbers::pi * 7);
                    BLPoint point{position, 0.025 * sine * sine};
                    for (int turn = 0; turn < edge; ++turn) point = {1 - point.y, point.x};
                    points.push_back(point);
                }
            }
        }
        for (auto& point : points) { point.x *= side; point.y *= side; }
        parts.push_back(std::move(polygon));
    } else {
        Part rectangle{Part::Kind::rectangle, 0, 0, double(side), double(side), 0, corners};
        if (shape == "rounded") rectangle.radius = side * (side == 1 ? (size >= 21 && size < 37 ? 0.1 : 0.2) : 0.25);
        else if (shape == "connected-rounded") rectangle.radius = side / 3.0;
        else if (shape == "classy" || shape == "leaf" || shape == "leaf-reverse" || shape == "teardrop" || shape == "rounded-top-left" || shape == "rounded-top-right" || shape == "rounded-bottom-left" || shape == "rounded-bottom-right") {
            rectangle.radius = side * (side >= 5 && (shape.starts_with("rounded-") || shape == "leaf" || shape == "leaf-reverse") ? 0.35 : 0.5);
            if (shape == "classy" || shape == "rounded-top-left") rectangle.corners = 1;
            else if (shape == "leaf") rectangle.corners = 5;
            else if (shape == "leaf-reverse") rectangle.corners = 10;
            else if (shape == "teardrop") rectangle.corners = 14;
            else if (shape == "rounded-top-right") rectangle.corners = 2;
            else if (shape == "rounded-bottom-right") rectangle.corners = 4;
            else rectangle.corners = 8;
        } else if (shape == "horizontal" || shape == "horizontal-bars") {
            rectangle.y = side * 0.15; rectangle.height = side * 0.7; rectangle.radius = side * 0.35;
        } else if (shape == "vertical" || shape == "vertical-bars") {
            rectangle.x = side * 0.15; rectangle.width = side * 0.7; rectangle.radius = side * 0.35;
        } else if (shape == "inset-square") {
            rectangle.x = rectangle.y = side * 0.12;
            rectangle.width = rectangle.height = side * 0.76;
        }
        parts.push_back(std::move(rectangle));
    }
    return parts;
}

void paint_shape(BLContext& drawing, const std::vector<Part>& parts, int dimension, BLRgba32 color, double stroke = 0) {
    for (const auto& part : parts) {
        BLPath path;
        if (part.kind == Part::Kind::polygon) {
            const double factor = 1 - 1.0 / dimension;
            path.move_to(part.points.front().x * factor, part.points.front().y * factor);
            for (std::size_t index = 1; index < part.points.size(); ++index)
                path.line_to(part.points[index].x * factor, part.points[index].y * factor);
            path.close();
        } else if (part.kind == Part::Kind::ellipse) {
            path.add_ellipse(BLEllipse{part.x + part.width / 2, part.y + part.height / 2, part.width / 2, part.height / 2});
        } else if (part.radius == 0) {
            path.add_rect(part.x, part.y, part.width, part.height);
        } else {
            const double left = part.x, top = part.y, right = left + part.width, bottom = top + part.height;
            const double radius = std::min({part.radius * (1. - stroke), part.width / 2, part.height / 2});
            const double tl = part.corners & 1 ? radius : 0;
            const double tr = part.corners & 2 ? radius : 0;
            const double br = part.corners & 4 ? radius : 0;
            const double bl = part.corners & 8 ? radius : 0;
            constexpr double curve = 0.5522847498307936;
            path.move_to(left + tl, top);
            path.line_to(right - tr, top);
            if (tr) path.cubic_to(right - tr + tr * curve, top, right, top + tr - tr * curve, right, top + tr);
            else path.line_to(right, top);
            path.line_to(right, bottom - br);
            if (br) path.cubic_to(right, bottom - br + br * curve, right - br + br * curve, bottom, right - br, bottom);
            else path.line_to(right, bottom);
            path.line_to(left + bl, bottom);
            if (bl) path.cubic_to(left + bl - bl * curve, bottom, left, bottom - bl + bl * curve, left, bottom - bl);
            else path.line_to(left, bottom);
            path.line_to(left, top + tl);
            if (tl) path.cubic_to(left, top + tl - tl * curve, left + tl - tl * curve, top, left + tl, top);
            else path.line_to(left, top);
            path.close();
        }
        if (drawing.fill_path(path, color) != BL_SUCCESS) throw std::runtime_error("Unable to rasterize QR geometry.");
        if (stroke) {
            drawing.set_stroke_width(stroke);
            drawing.stroke_path(path, color);
        }
    }
}

void paint_eye(BLContext& drawing, const std::vector<Primitive>& eye, int n, int size, int scale, double stroke) {
    drawing.clip_to_rect(0, 0, n, n);
    for (const auto& part : eye) {
        drawing.save();
        drawing.translate(part.column, part.row);
        const auto& rgb = part.color;
        paint_shape(drawing, shape_geometry(part.shape, part.side, part.corners, size),
                    part.side * scale * 4, BLRgba32{rgb[0], rgb[1], rgb[2]}, part.stroke * stroke);
        drawing.restore();
    }
}

std::vector<std::uint8_t> rasterize_shape(const Shape& shape, int scale) {
    const int side = shape.side;
    const int resolution = scale * 4;
    const int dimension = side * resolution;
    BLImage image;
    if (image.create(dimension, dimension, BL_FORMAT_PRGB32) != BL_SUCCESS) throw std::bad_alloc();
    BLContext drawing(image);
    drawing.clear_all();
    drawing.scale(resolution);
    paint_shape(drawing, shape.parts, dimension, BLRgba32{0xffffffffu}, shape.stroke);
    drawing.end();
    BLImageData data;
    if (image.get_data(&data) != BL_SUCCESS) throw std::runtime_error("Unable to read QR raster mask.");
    const int output_side = side * scale;
    std::vector<std::uint8_t> result(std::size_t(output_side) * output_side);
    for (int y = 0; y < output_side; ++y) {
        for (int x = 0; x < output_side; ++x) {
            unsigned sum = 0;
            for (int dy = 0; dy < 4; ++dy) {
                const auto* row = reinterpret_cast<const std::uint32_t*>(static_cast<const std::uint8_t*>(data.pixel_data) + (y * 4 + dy) * data.stride);
                for (int dx = 0; dx < 4; ++dx) sum += row[x * 4 + dx] >> 24;
            }
            result[std::size_t(y) * output_side + x] = static_cast<std::uint8_t>((sum + 8) / 16);
        }
    }
    return result;
}

}

struct MosaicScene::Geometry {
    int size = 0;
    int scale = 0;
    std::vector<Primitive> primitives;
    std::vector<Shape> shapes;

    void add_module(std::span<const std::uint8_t> matrix, int row, int column, std::string_view shape,
                    const std::array<std::uint8_t, 3>& color) {
        const int index = row * size + column;
        int corners = 15;
        if (shape == "connected-rounded" || shape == "horizontal-bars" || shape == "vertical-bars") {
            const bool above = row > 0 && matrix[index - size];
            const bool below = row + 1 < size && matrix[index + size];
            const bool left = column > 0 && matrix[index - 1];
            const bool right = column + 1 < size && matrix[index + 1];
            corners = (!above && !left) | ((!above && !right) << 1) | ((!below && !right) << 2) | ((!below && !left) << 3);
            if (shape == "horizontal-bars") corners = (left ? 0 : 9) | (right ? 0 : 6);
            else if (shape == "vertical-bars") corners = (above ? 0 : 3) | (below ? 0 : 12);
        } else if (shape == "random-dots" || shape == "mosaic") corners = (row * 17 + column * 29 + row * column * 7) % 16;
        primitives.push_back({shape, column + 4, row + 4, 1, color, corners});
    }

    void prepare_shapes() {
        std::map<std::tuple<std::string_view, int, int, double>, std::size_t> indices;
        for (auto& primitive : primitives) {
            const auto key = std::tuple{primitive.shape, primitive.side, primitive.corners, primitive.stroke};
            auto found = indices.find(key);
            if (found == indices.end()) {
                const auto index = shapes.size();
                shapes.push_back({primitive.side, shape_geometry(primitive.shape, primitive.side, primitive.corners, size), primitive.stroke});
                found = indices.emplace(key, index).first;
            }
            primitive.geometry = found->second;
        }
    }
};

std::span<const Style> body_styles() { return bodies; }
std::span<const Style> eye_frame_styles() { return frames; }
std::span<const Style> eye_ball_styles() { return balls; }

MosaicScene::MosaicScene(const MosaicDesign& design, int scale, std::string_view body_shape, std::string_view eye_frame, std::string_view eye_ball)
    : geometry_(std::make_unique<Geometry>()) {
    if (std::none_of(std::begin(bodies), std::end(bodies), [body_shape](const auto& style) { return style.id == body_shape; })) throw std::invalid_argument("Choose a valid QR body shape.");
    if (std::none_of(std::begin(frames), std::end(frames), [eye_frame](const auto& style) { return style.id == eye_frame; })) throw std::invalid_argument("Choose a valid eye frame shape.");
    if (std::none_of(std::begin(balls), std::end(balls), [eye_ball](const auto& style) { return style.id == eye_ball; })) throw std::invalid_argument("Choose a valid eye ball shape.");
    if (scale < 3 || scale > 24 || scale % 3) throw std::invalid_argument("QR scale must be a multiple of 3 between 3 and 24.");
    const int size = design.size;
    geometry_->size = size;
    geometry_->scale = scale;
    const std::array module_shapes{
        body_shape,
        eye_frame == "follow-body" ? body_shape : eye_frame == "rounded-dots" ? std::string_view{"rounded"} : std::string_view{},
        eye_ball == "follow-body" ? body_shape : eye_ball == "dots" ? std::string_view{"rounded"} : std::string_view{}
    };
    std::vector<std::uint8_t> finder_roles(std::size_t(size) * size);
    std::vector<std::pair<int, int>> finders;
    auto& primitives = geometry_->primitives;
    for (const auto [row, column] : {std::pair{0, 0}, std::pair{0, size - 7}, std::pair{size - 7, 0}, std::pair{size - 7, size - 7}}) {
        bool is_finder = true;
        for (int y = 0; y < 7 && is_finder; ++y) {
            for (int x = 0; x < 7; ++x) {
                const auto index = std::size_t(row + y) * size + column + x;
                const bool expected = x == 0 || x == 6 || y == 0 || y == 6 || (x >= 2 && x <= 4 && y >= 2 && y <= 4);
                if (design.writable[index] || bool(design.matrix[index]) != expected) { is_finder = false; break; }
            }
        }
        if (!is_finder) continue;
        finders.emplace_back(row, column);
        for (int y = 0; y < 7; ++y)
            for (int x = 0; x < 7; ++x)
                finder_roles[std::size_t(row + y) * size + column + x] = x >= 2 && x <= 4 && y >= 2 && y <= 4 ? 2 : 1;
        if (module_shapes[1].empty()) {
            const auto center = (std::size_t(row + 3) * size + column + 3) * 3;
            const std::array<std::uint8_t, 3> color{design.colors[center], design.colors[center + 1], design.colors[center + 2]};
            add_eye_frame(primitives, eye_frame, column + 4, row + 4, 7, color);
        }
    }
    for (int row = 0; row < size; ++row) {
        for (int column = 0; column < size; ++column) {
            const auto index = std::size_t(row) * size + column;
            if (!design.matrix[index]) continue;
            const auto role = finder_roles[index];
            const auto shape = module_shapes[role];
            if (shape.empty()) continue;
            const std::array<std::uint8_t, 3> color{design.colors[index * 3], design.colors[index * 3 + 1], design.colors[index * 3 + 2]};
            geometry_->add_module(design.matrix, row, column, shape, color);
        }
    }
    if (module_shapes[2].empty()) {
        for (const auto [row, column] : finders) {
            const auto center = (std::size_t(row + 3) * size + column + 3) * 3;
            primitives.push_back({eye_ball, column + 6, row + 6, 3, {design.colors[center], design.colors[center + 1], design.colors[center + 2]}, 15});
        }
    }
    geometry_->prepare_shapes();
}

MosaicScene::MosaicScene(const QrCode& qr, int scale, std::string_view body_shape, std::string_view eye_frame,
                         std::string_view eye_ball, std::span<const std::uint8_t> ink)
    : geometry_(std::make_unique<Geometry>()) {
    geometry_->size = qr.size;
    geometry_->scale = scale;
    std::array<std::uint8_t, 3> color{};
    if (!ink.empty()) std::copy_n(ink.begin(), 3, color.begin());
    const auto patterns = eye_patterns(eye_frame, eye_ball, color);
    for (int row = 0; row < qr.size; ++row) {
        for (int column = 0; column < qr.size; ++column) {
            const int index = row * qr.size + column;
            if (!qr.matrix[index]) continue;
            const auto role = qr.roles[index];
            if (role != ModuleRole::finder && role != ModuleRole::alignment) {
                geometry_->add_module(qr.matrix, row, column, body_shape, {});
                continue;
            }
            const int n = eye_size(qr, column, row);
            if (!n) continue;
            for (auto part : patterns[n == 7]) {
                part.column += column + 4;
                part.row += row + 4;
                part.stroke *= picture_eye_stroke;
                geometry_->primitives.push_back(part);
            }
        }
    }
    geometry_->prepare_shapes();
}

MosaicScene::~MosaicScene() = default;

Image MosaicScene::rasterize() const {
    const int scale = geometry_->scale;
    const int image_size = (geometry_->size + 8) * scale;
    Image result{image_size, image_size, std::vector<std::uint8_t>(std::size_t(image_size) * image_size * 4, 255)};
    std::vector<std::vector<std::uint8_t>> masks;
    masks.reserve(geometry_->shapes.size());
    for (const auto& shape : geometry_->shapes) masks.push_back(rasterize_shape(shape, scale));
    for (const auto& primitive : geometry_->primitives) {
        const auto& mask = masks[primitive.geometry];
        const int side = primitive.side * scale;
        for (int y = 0; y < side; ++y) {
            for (int x = 0; x < side; ++x) {
                const unsigned alpha = mask[std::size_t(y) * side + x];
                const auto target = (std::size_t(primitive.row * scale + y) * image_size + primitive.column * scale + x) * 4;
                for (int channel = 0; channel < 3; ++channel)
                    result.pixels[target + channel] = static_cast<std::uint8_t>((result.pixels[target + channel] * (255 - alpha) + primitive.color[channel] * alpha + 127) / 255);
            }
        }
    }
    return result;
}

std::string MosaicScene::svg() const {
    const int size = geometry_->size;
    const int image_size = (size + 8) * geometry_->scale;
    std::ostringstream svg;
    svg.imbue(std::locale::classic());
    svg << std::setprecision(12) << "<?xml version=\"1.0\" encoding=\"utf-8\"?><svg xmlns=\"http://www.w3.org/2000/svg\" width=\"" << image_size << "\" height=\"" << image_size << "\" viewBox=\"0 0 " << size + 8 << ' ' << size + 8 << "\"><rect width=\"100%\" height=\"100%\" fill=\"white\"/>";
    for (const auto& primitive : geometry_->primitives) {
        std::ostringstream color;
        color << '#' << std::hex << std::setfill('0');
        for (const auto channel : primitive.color) color << std::setw(2) << int(channel);
        for (const auto& part : geometry_->shapes[primitive.geometry].parts) {
            const double x = primitive.column + part.x, y = primitive.row + part.y;
            if (part.kind == Part::Kind::polygon) {
                svg << "<polygon points=\"";
                for (const auto point : part.points) svg << primitive.column + point.x << ',' << primitive.row + point.y << ' ';
                svg << '"';
            } else if (part.kind == Part::Kind::ellipse) {
                svg << "<ellipse cx=\"" << x + part.width / 2 << "\" cy=\"" << y + part.height / 2 << "\" rx=\"" << part.width / 2 << "\" ry=\"" << part.height / 2 << '"';
            } else if (part.radius && part.corners != 15) {
                const double tl = part.corners & 1 ? part.radius : 0;
                const double tr = part.corners & 2 ? part.radius : 0;
                const double br = part.corners & 4 ? part.radius : 0;
                const double bl = part.corners & 8 ? part.radius : 0;
                svg << "<path d=\"M " << x + tl << ' ' << y << " H " << x + part.width - tr << " A " << tr << ' ' << tr << " 0 0 1 " << x + part.width << ' ' << y + tr;
                svg << " V " << y + part.height - br << " A " << br << ' ' << br << " 0 0 1 " << x + part.width - br << ' ' << y + part.height;
                svg << " H " << x + bl << " A " << bl << ' ' << bl << " 0 0 1 " << x << ' ' << y + part.height - bl;
                svg << " V " << y + tl << " A " << tl << ' ' << tl << " 0 0 1 " << x + tl << ' ' << y << " Z\"";
            } else {
                svg << "<rect x=\"" << x << "\" y=\"" << y << "\" width=\"" << part.width << "\" height=\"" << part.height << "\" rx=\"" << part.radius << '"';
            }
            if (primitive.stroke) svg << " stroke=\"" << color.str() << "\" stroke-width=\"" << primitive.stroke << '"';
            svg << " fill=\"" << color.str() << "\"/>";
        }
    }
    svg << "</svg>";
    return svg.str();
}

PictureRenderer::PictureRenderer(const Animation& artwork, const Animation* foreground, int size, int scale,
                                 std::string_view frame, std::string_view ball) : scale_(scale) {
    for (std::size_t i = 0; i < artwork.frames.size(); ++i) {
        auto& image = frames_.emplace_back(resize_image(artwork.frames[i].image, size * 3, size * 3));
        if (foreground) {
            const auto source = resize_image(foreground->frames[i].image, image.width, image.height);
            for (std::size_t a = 3; a < image.pixels.size(); a += 4) image.pixels[a] = source.pixels[a];
        }
    }
    const auto patterns = eye_patterns(frame, ball, {});
    for (int n : {5, 7}) {
        const int side = n * scale;
        BLImage raster;
        if (raster.create(side, side, BL_FORMAT_PRGB32) != BL_SUCCESS) throw std::bad_alloc();
        BLContext drawing(raster);
        drawing.fill_all(BLRgba32{0xffffffffu});
        drawing.scale(scale);
        paint_eye(drawing, patterns[n == 7], n, size, scale, std::max(picture_eye_stroke, 1. / scale));
        BLImageData data;
        if (drawing.end() != BL_SUCCESS || raster.get_data(&data) != BL_SUCCESS)
            throw std::runtime_error("Unable to render picture eyes.");
        auto& mask = eyes_[n == 7];
        mask.resize(side * side);
        for (int y = 0; y < side; ++y) {
            const auto* row = static_cast<const std::uint8_t*>(data.pixel_data) + y * data.stride;
            for (int x = 0; x < side; ++x) mask[y * side + x] = 255 - row[x * 4 + 1];
        }
    }
}

Image PictureRenderer::render(const QrCode& qr, std::size_t frame, std::span<const std::uint8_t> colors) const {
    const int interior = qr.size * 3;
    const auto& artwork = frames_[frame];
    const int side = (qr.size + 8) * scale_;
    const int factor = scale_ / 3;
    Image result{side, side, std::vector<std::uint8_t>(std::size_t(side) * side * 4, 255)};
    for (int row = 0; row < qr.size; ++row) {
        for (int column = 0; column < qr.size; ++column) {
            const auto module = std::size_t(row) * qr.size + column;
            const auto role = qr.roles[module];
            auto* target = result.pixels.data() + (std::size_t(row + 4) * side + column + 4) * scale_ * 4;
            if (role == ModuleRole::finder || role == ModuleRole::alignment) {
                const int n = eye_size(qr, column, row);
                if (!n) continue;
                const auto& mask = eyes_[n == 7];
                const int width = n * scale_;
                for (int y = 0; y < width; ++y) {
                    for (int x = 0; x < width; ++x) {
                        const unsigned alpha = mask[y * width + x];
                        const int sx = column * 3 + x / factor, sy = row * 3 + y / factor;
                        const auto* pixel = artwork.pixels.data() + (sy * interior + sx) * 4;
                        int opacity = 0;
                        if (role == ModuleRole::alignment) {
                            opacity = pixel[3];
                            if (x >= scale_ && y >= scale_ && x < width - scale_ && y < width - scale_)
                                opacity = scale_ == 3 ? opacity / 2 : opacity * 2 / 3;
                        }
                        const auto offset = (frame * qr.roles.size() + sy / 3 * qr.size + sx / 3) * 3;
                        for (int c = 0; c < 3; ++c) {
                            const auto ink = colors.empty() ? 0 : colors[offset + c];
                            const int paper = 255 - ((255 - pixel[c]) * opacity + 127) / 255;
                            target[(y * side + x) * 4 + c] = static_cast<std::uint8_t>((paper * (255 - alpha) + ink * alpha + 127) / 255);
                        }
                    }
                }
                continue;
            }
            const bool protected_module = role == ModuleRole::separator || role == ModuleRole::timing;
            const auto tone = qr.matrix[module] ? std::uint8_t{0} : std::uint8_t{255};
            for (int y = 0; y < 3; ++y) {
                auto* line = target + y * factor * side * 4;
                for (int x = 0; x < 3; ++x) {
                    const auto* pixel = artwork.pixels.data() + ((row * 3 + y) * interior + column * 3 + x) * 4;
                    const bool keep = protected_module || (x == 1 && y == 1);
                    for (int dx = 0; dx < factor; ++dx)
                        for (int channel = 0; channel < 3; ++channel)
                            line[(x * factor + dx) * 4 + channel] = keep ? tone : pixel[channel];
                }
                for (int dy = 1; dy < factor; ++dy)
                    std::copy_n(line, scale_ * 4, line + dy * side * 4);
            }
        }
    }
    return result;
}

struct StampRenderer::Artwork {
    int scale;
    bool stamp_frame, stamp_ball;
    std::array<std::vector<Primitive>, 2> eyes;
    BLImage original, single, cluster, frame, marker;
    double zoom, density, anchor_x, anchor_y, aspect;
    BLPixelConverter to_rgba;
};

StampRenderer::StampRenderer(const Image& reference, int scale, std::string_view frame, std::string_view ball,
                             const std::array<std::uint8_t, 3>& color)
    : profile(prepare_stamp_reference(reference)), artwork_(std::make_unique<Artwork>()) {
    auto& art = *artwork_;
    art.scale = scale;
    art.stamp_frame = frame == "stamp";
    art.stamp_ball = ball == "stamp";
    const int eye_luma = (77 * color[0] + 150 * color[1] + 29 * color[2]) / 256;
    if ((!art.stamp_frame || !art.stamp_ball) && 255 - eye_luma <= 24)
        throw std::invalid_argument("The eye color is too light to scan. Choose a darker logo background color or use Stamp for both eye shapes.");
    art.eyes = eye_patterns(frame, ball, color);

    const int left = profile.left, top = profile.top;
    const int width = profile.width, height = profile.height;
    const int side = std::max(width, height);
    Image tile{side, side, std::vector<std::uint8_t>(std::size_t(side) * side * 4)};
    for (int y = 0; y < height; ++y)
        std::copy_n(reference.pixels.data() + ((top + y) * reference.width + left) * 4, width * 4,
                    tile.pixels.data() + (((side - height) / 2 + y) * side + (side - width) / 2) * 4);
    art.anchor_x = (profile.origin_x + (side - width) / 2) / side;
    art.anchor_y = (profile.origin_y + (side - height) / 2) / side;
    art.density = profile.density;
    art.aspect = double(width) / height;

    BLFormatInfo rgba{};
    rgba.depth = 32;
    rgba.flags = BL_FORMAT_FLAG_RGBA;
    rgba.add_flags(BL_FORMAT_FLAG_LE);
    rgba.set_sizes(8, 8, 8, 8);
    rgba.set_shifts(0, 8, 16, 24);
    BLPixelConverter from_rgba;
    if (from_rgba.create(bl_format_info[BL_FORMAT_PRGB32], rgba) != BL_SUCCESS ||
        art.to_rgba.create(rgba, bl_format_info[BL_FORMAT_PRGB32]) != BL_SUCCESS)
        throw std::runtime_error("Unable to convert stamp colors.");

    BLImageData original;
    if (art.original.create(reference.width, reference.height, BL_FORMAT_PRGB32) != BL_SUCCESS ||
        art.original.make_mutable(&original) != BL_SUCCESS) throw std::bad_alloc();
    from_rgba.convert_rect(original.pixel_data, original.stride, reference.pixels.data(), reference.width * 4,
                           reference.width, reference.height);

    const int cluster_size = scale * StampReference::max_span;
    auto cluster = resize_image(tile, cluster_size, cluster_size);
    const bool sparse = art.density < .375;
    if (sparse || resize_image(tile, 3, 3, true).pixels[4 * 4 + 3] < 140) {
        const int columns = std::max(sparse ? 5 : 4, static_cast<int>(std::ceil(1.5 * side / width)));
        const int rows = std::max(sparse ? 5 : 4, static_cast<int>(std::ceil(1.5 * side / height)));
        const double factor = sparse ? .58 : .4;
        const double pitch = side * (sparse ? .78 : .36);
        const BLRectI bounds(left, top, width, height);
        const double origin_x = profile.origin_x, origin_y = profile.origin_y;
        BLImage group(side, side, BL_FORMAT_PRGB32);
        BLContext drawing(group);
        drawing.clear_all();
        drawing.set_pattern_quality(BL_PATTERN_QUALITY_BILINEAR);
        for (int row = 0; row < rows; ++row) {
            for (int column = 0; column < columns; ++column) {
                const double x = side * .5 + (column - (columns - 1) * .5) * pitch / columns;
                const double y = side * .5 + (row - (rows - 1) * .5) * pitch / rows;
                drawing.blit_image(BLRect(x - factor * origin_x, y - factor * origin_y, width * factor, height * factor),
                                   art.original, bounds);
            }
        }
        drawing.blit_image(BLPoint(side * .5 - origin_x, side * .5 - origin_y), art.original, bounds);
        BLImageData data;
        if (drawing.end() != BL_SUCCESS || group.get_data(&data) != BL_SUCCESS)
            throw std::runtime_error("Unable to arrange the stamp images.");
        art.to_rgba.convert_rect(tile.pixels.data(), side * 4, data.pixel_data, data.stride, side, side);
        art.anchor_x = art.anchor_y = .5;
        art.density = .6;
        art.aspect = 1.;
    }
    art.zoom = std::clamp(std::sqrt(.8 / art.density), 1., 1.32);

    const int marker_low = art.stamp_frame ? 48 : std::max(48, eye_luma / 2);
    const std::array layers{
        std::tuple{&art.single, scale, 0, 120},
        std::tuple{&art.cluster, cluster_size, 0, 120},
        std::tuple{&art.frame, scale, 0, 84},
        std::tuple{&art.marker, scale * 3, marker_low, marker_low + 20}
    };
    for (const auto& [layer, dimension, low, high] : layers) {
        auto image = layer == &art.cluster ? std::move(cluster) : resize_image(tile, dimension, dimension);
        const int knee = (high - low) * 2 / 3;
        for (std::size_t i = 0; i < image.pixels.size(); i += 4) {
            auto* rgb = image.pixels.data() + i;
            const int light = (77 * rgb[0] + 150 * rgb[1] + 29 * rgb[2]) / 256;
            const int luma = low + std::min(light, knee) + std::max(0, light - knee) * (high - low - knee) / (255 - knee);
            if (luma == light) continue;
            const int range = light - std::min({rgb[0], rgb[1], rgb[2]});
            for (int c = 0; c < 3; ++c)
                rgb[c] = static_cast<std::uint8_t>(std::clamp(luma + (rgb[c] - light) * luma / std::max(luma, range), 0, 255));
        }
        BLImageData data;
        if (layer->create(dimension, dimension, BL_FORMAT_PRGB32) != BL_SUCCESS || layer->make_mutable(&data) != BL_SUCCESS)
            throw std::bad_alloc();
        from_rgba.convert_rect(data.pixel_data, data.stride, image.pixels.data(), dimension * 4, dimension, dimension);
    }
}

StampRenderer::~StampRenderer() = default;

Image StampRenderer::render(const QrCode& qr, const StampDesign& design, const StampCenter& center, unsigned attempt) const {
    const auto& art = *artwork_;
    const int size = qr.size;
    const int side = (size + 8) * art.scale;
    const BLRgba32 paper{0xffffffffu};
    BLImage raster;
    if (raster.create(side, side, BL_FORMAT_PRGB32) != BL_SUCCESS) throw std::bad_alloc();
    BLContext drawing(raster);
    drawing.fill_all(paper);
    drawing.scale(art.scale);
    drawing.translate(4., 4.);
    drawing.clip_to_rect(0, 0, size, size);
    drawing.set_pattern_quality(BL_PATTERN_QUALITY_BILINEAR);
    drawing.save();
    if (center.rotation) drawing.rotate(-center.rotation * std::numbers::pi / 180, size * .5, size * .5);
    const double coverage = .2 * std::min(3u, attempt - 1);
    const double eye_stroke = std::max(coverage * .5, .75 / art.scale);
    for (const auto& stamp : design.body) {
        const double width = stamp.grouped ? stamp.width : std::lerp(stamp.width, 1., coverage) * art.zoom;
        const double anchor_x = stamp.grouped ? .5 : art.anchor_x;
        const double anchor_y = stamp.grouped ? .5 : art.anchor_y;
        drawing.save();
        drawing.translate(stamp.x, stamp.y);
        drawing.rotate(stamp.angle);
        drawing.blit_image(BLRect(-width * anchor_x, -width * anchor_y, width, width),
                           stamp.grouped ? art.cluster : art.single);
        drawing.restore();
    }

    if (!center.rotation && design.rotation)
        drawing.rotate(-design.rotation * std::numbers::pi / 180, size * .5, size * .5);
    const double inset_x = .5 - art.zoom * art.anchor_x;
    const double inset_y = .5 - art.zoom * art.anchor_y;
    for (int y = 0; y < size; ++y) {
        for (int x = 0; x < size; ++x) {
            const int index = y * size + x;
            const auto role = qr.roles[index];
            if (role == ModuleRole::data || role == ModuleRole::remainder) continue;
            if (role != ModuleRole::finder && role != ModuleRole::alignment) {
                drawing.fill_rect(x, y, 1., 1., paper);
                if (qr.matrix[index] && (center.reserved.empty() || !center.reserved[index]))
                    drawing.blit_image(BLRect(x + inset_x, y + inset_y, art.zoom, art.zoom), art.frame);
                continue;
            }
            const int n = eye_size(qr, x, y);
            if (!n) continue;
            drawing.fill_rect(x, y, n, n, paper);
            if (role == ModuleRole::alignment && !center.reserved.empty()) {
                bool covered = false;
                for (int row = 0; row < n; ++row)
                    for (int column = 0; column < n; ++column)
                        if (center.reserved[index + row * size + column]) covered = true;
                if (covered) continue;
            }
            if (art.stamp_frame) {
                const int count = static_cast<int>(std::ceil((n - 1) / std::clamp(art.density, .35, 1.)));
                drawing.save();
                drawing.translate(x + n * .5, y + n * .5);
                for (int edge = 0; edge < 4; ++edge) {
                    for (int i = 0; i < count; ++i) {
                        const double dx = double(i) * (n - 1) / count;
                        drawing.blit_image(BLRect(dx - n * .5 + inset_x, -n * .5 + inset_y, art.zoom, art.zoom), art.frame);
                    }
                    drawing.rotate(std::numbers::pi * .5);
                }
                drawing.restore();
                drawing.fill_round_rect(x + 1, y + 1, n - 2, n - 2, .28, .28, paper);
            }
            if (!art.eyes[n == 7].empty()) {
                drawing.save();
                drawing.translate(x + n * .5, y + n * .5);
                drawing.rotate(design.rotation * std::numbers::pi / 180);
                drawing.translate(-n * .5, -n * .5);
                paint_eye(drawing, art.eyes[n == 7], n, size, art.scale, eye_stroke);
                drawing.restore();
            }
            if (art.stamp_ball) {
                drawing.save();
                drawing.clip_to_rect(x + 2, y + 2, n - 4, n - 4);
                drawing.translate(x + n * .5, y + n * .5);
                drawing.rotate(design.rotation * std::numbers::pi / 180);
                const bool narrow = n == 7 && (art.density < .5 || art.aspect < .72 || art.aspect > 1.4 ||
                                                 (attempt > 2 && art.density < .75));
                if (narrow) {
                    const double spread = .3 * std::min(attempt, 3u);
                    for (double offset : {-1., 0., 1.}) {
                        for (double shift : {spread, 0., -spread}) {
                            const double dx = art.aspect < 1. ? offset : shift;
                            const double dy = art.aspect < 1. ? shift : offset;
                            drawing.blit_image(BLRect(dx - 1.2, dy - 1.2, 2.4, 2.4), art.marker);
                        }
                    }
                }
                const double width = (n - 4) * (narrow ? 1. : art.zoom) * (art.stamp_frame ? 1. : 1. - .25 * coverage);
                drawing.blit_image(BLRect(-width * (narrow ? .5 : art.anchor_x), -width * (narrow ? .5 : art.anchor_y),
                                           width, width), art.marker);
                drawing.restore();
            }
        }
    }
    drawing.restore();
    if (center.width) {
        drawing.blit_image(BLRect((size - center.width) * .5, (size - center.height) * .5, center.width, center.height),
                           art.original, BLRectI(profile.left, profile.top, profile.width, profile.height));
    }
    BLImageData data;
    if (drawing.end() != BL_SUCCESS || raster.get_data(&data) != BL_SUCCESS)
        throw std::runtime_error("Unable to render QR stamps.");
    Image result{side, side, std::vector<std::uint8_t>(std::size_t(side) * side * 4)};
    art.to_rgba.convert_rect(result.pixels.data(), side * 4, data.pixel_data, data.stride, side, side);
    return result;
}

std::string render_style_preview(std::string_view category, std::string_view key) {
    MosaicDesign design;
    std::string_view body = "rounded", frame = "rounded-dots", ball = "dots", view_box;
    if (category == "body") {
        design.size = 7;
        design.matrix = {1,0,0,1,1,0,1, 1,1,0,0,1,0,1, 0,1,0,1,1,1,0, 1,1,1,0,1,0,1, 1,0,1,0,0,1,1, 0,1,1,1,0,0,1, 1,0,0,1,1,1,0};
        design.writable.assign(49, 1);
        body = key;
        view_box = "3.7 3.7 7.6 7.6";
    } else if (category == "eye_frame" || category == "eye_ball") {
        design.size = 21;
        design.matrix.assign(441, 0);
        design.writable.assign(441, 1);
        for (const auto [row, column] : {std::pair{0, 0}, std::pair{0, 14}, std::pair{14, 0}}) {
            for (int y = 0; y < 7; ++y) {
                for (int x = 0; x < 7; ++x) {
                    const auto index = std::size_t(row + y) * 21 + column + x;
                    design.matrix[index] = x == 0 || x == 6 || y == 0 || y == 6 || (x >= 2 && x <= 4 && y >= 2 && y <= 4);
                    design.writable[index] = 0;
                }
            }
        }
        for (int position = 8; position < 13; ++position) {
            design.matrix[6 * 21 + position] = design.matrix[position * 21 + 6] = position % 2 == 0;
            design.writable[6 * 21 + position] = design.writable[position * 21 + 6] = 0;
        }
        if (category == "eye_frame") { frame = key; view_box = "3.6 3.6 7.8 7.8"; }
        else { ball = key; view_box = "5.7 5.7 3.6 3.6"; }
    } else throw std::invalid_argument("Choose a valid QR style preview.");
    design.colors.assign(std::size_t(design.size) * design.size * 3, 0);
    auto result = MosaicScene(design, 12, body, frame, ball).svg();
    const auto width = result.find(" width=\"");
    const auto viewport = result.find("><rect", width);
    result.replace(width, viewport - width, " width=\"88\" height=\"88\" viewBox=\"" + std::string(view_box) + '"');
    if (category == "eye_frame") result.insert(result.size() - 6, "<rect x=\"6\" y=\"6\" width=\"3\" height=\"3\" fill=\"white\"/>");
    return result;
}

}
