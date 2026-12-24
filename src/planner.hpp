#pragma once

#include "image.hpp"

#include <array>
#include <cstdint>
#include <span>
#include <string_view>
#include <utility>
#include <vector>

namespace openqr {

enum class ModuleRole : std::uint8_t { data, finder, separator, alignment, timing, format, version, dark, remainder };

struct QrCode {
    int version = 0;
    int size = 0;
    int mask = 0;
    char error_correction = 'H';
    std::vector<std::uint8_t> matrix;
    std::vector<ModuleRole> roles;
    std::vector<int> codeword_blocks;
    std::vector<int> block_capacities;
    int data_capacity_bits = 0;
};

struct MosaicReference {
    int size = 0;
    bool has_artwork = false;
    std::vector<std::uint8_t> ink_colors;
    std::vector<std::uint8_t> target;
    std::vector<std::uint8_t> contours;
    std::vector<double> weights;
    Image pixel_art;
};

struct MosaicDesign {
    int size = 0;
    std::vector<std::uint8_t> matrix;
    std::vector<std::uint8_t> colors;
    std::vector<std::uint8_t> writable;
    std::vector<int> block_errors;
    std::vector<int> block_capacities;
    int changed_modules = 0;
    int changed_codewords = 0;
    int rotation = 0;
    double visual_error = 0;
    double texture_error = 0;
    double balance_error = 0;
    double score = 0;
};

struct Stamp {
    double x, y, width, angle;
    bool grouped;
};

struct StampReference {
    static constexpr int max_span = 6;

    struct Placement {
        double x, y, angle;
        std::vector<std::pair<int, int>> fringe;
    };

    struct Pattern {
        double width;
        std::vector<std::pair<int, int>> cells;
        std::vector<Placement> placements;
    };

    int left, top, width, height, canvas;
    double origin_x, origin_y, density;
    std::vector<int> coverage;
    std::vector<std::uint8_t> dark;
    std::vector<Pattern> patterns;
};

struct StampCenter {
    double width = 0, height = 0;
    int rotation = 0;
    std::vector<std::uint8_t> reserved;
    std::vector<int> block_errors;
};

struct StampDesign {
    std::vector<Stamp> body;
    int rotation = 0;
};

QrCode encode_qr(std::span<const std::uint8_t> payload, int version, char error_correction, int mask = -1);
MosaicReference prepare_mosaic_reference(const PreparedArtwork& artwork, int size);
std::vector<std::uint8_t> picture_eye_colors(const QrCode& qr, const Animation& reference);
std::vector<MosaicDesign> design_mosaics(const QrCode& qr, const MosaicReference* reference,
                                       std::uint32_t seed, int recovery_margin,
                                       bool color, double edit_fraction);
StampReference prepare_stamp_reference(const Image& image);
std::vector<StampCenter> fit_stamp_centers(std::span<const QrCode> masks, const StampReference& reference,
                                           int recovery_margin, double max_extent);
std::vector<std::int32_t> stamp_errors(const QrCode& qr, std::span<const std::uint8_t> scanned);
StampDesign design_stamps(const QrCode& qr, const StampReference& reference, const StampCenter& center,
                          const MosaicDesign* mosaic, const MosaicReference* target, std::uint32_t seed, int round);

}
