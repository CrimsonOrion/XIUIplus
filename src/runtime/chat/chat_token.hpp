#pragma once

#include <cstddef>
#include <cstdint>
#include <string>
#include <string_view>

namespace xiui
{
    // Glyphs from the game's gaiji font, kept in text as private-use characters U+E000-U+E009: the auto-translate
    // caps (0, 1), then the element symbols (2-9: Fire, Ice, Wind, Earth, Lightning, Water, Light, Dark).
    inline constexpr std::string_view chat_cap_open = "\xEE\x80\x80", chat_cap_close = "\xEE\x80\x81";
    inline constexpr int chat_first_element_glyph = 2, chat_glyph_count = 10;
    inline constexpr std::string_view chat_element_names[]{"Fire", "Ice", "Wind", "Earth", "Lightning", "Water", "Light", "Dark"};

    inline auto ChatGlyph(const int glyph) -> std::string
    { return {static_cast<char>(0xEE), static_cast<char>(0x80), static_cast<char>(0x80 + glyph)}; }

    // The glyph at this byte offset (0 and 1 are the caps), or -1.
    inline auto ChatCapAt(const std::string_view text, const size_t at) -> int
    {
        if (at > text.size() || text.size() - at < 3 || static_cast<uint8_t>(text[at]) != 0xEE || static_cast<uint8_t>(text[at + 1]) != 0x80)
            return -1;
        const int glyph = static_cast<uint8_t>(text[at + 2]) - 0x80;
        return glyph >= 0 && glyph < chat_glyph_count ? glyph : -1;
    }

    inline auto ChatTokenSize(const std::string_view text, const size_t at) -> size_t
    {
        if (at > text.size() || text.size() - at < 6 || static_cast<uint8_t>(text[at]) != 0xFD || static_cast<uint8_t>(text[at + 5]) != 0xFD) return 0;
        for (size_t i = 1; i < 5; ++i) if (text[at + i] == '\0') return 0;
        return 6;
    }

    inline auto ChatToken(const uint16_t id, const uint8_t language = 2) -> std::string
    {
        if ((id & 255) == 0 || (id >> 8) == 0) return {};
        return {static_cast<char>(0xFD), 2, static_cast<char>(language), static_cast<char>(id >> 8), static_cast<char>(id & 255), static_cast<char>(0xFD)};
    }
}
