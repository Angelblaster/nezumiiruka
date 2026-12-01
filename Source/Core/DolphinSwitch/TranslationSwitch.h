// Copyright 2026 Dolphin Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

// UI translation for the Switch frontend.
//
// The menus are written in English. Translations live in a TSV table (Languages/switch/<lang>.tsv,
// packed into the romfs as translations/<lang>.tsv). A copy in <user folder>/Translations/ on the
// SD card overrides individual entries without rebuilding. Every borealis Label, the system
// keyboard texts, the pause menu and the on-screen messages are passed through Tr(), so most UI
// text needs no change in the code that produces it.
//
// Strings that hold fmt replacement fields ({} etc.) also act as patterns: the formatted English
// text is matched against the literal parts, and the captured values are put into the
// translation. Nothing is ever formatted with a translated format string, so a broken table
// entry can at worst show the wrong text, never crash.

#pragma once

#include <optional>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

#include <fmt/format.h>

namespace SwitchTranslation
{
inline constexpr std::string_view LANGUAGE_KOREAN = "ko";
inline constexpr std::string_view LANGUAGE_ENGLISH = "en";

// Loads the table for Config::SWITCH_UI_LANGUAGE and installs the borealis, keyboard and OSD
// hooks. Needs the romfs and the configuration to be ready.
void Initialize();

// Switches the UI language. Text that is already on screen keeps its language until the view
// showing it is rebuilt.
void SetLanguage(std::string_view language);

// Whether a translation table is in use (false for English).
bool IsActive();

// Translates one piece of UI text. Text without a translation is returned unchanged.
std::string Tr(std::string_view text);

// Marks text that must be shown exactly as it is (game titles, cheat names, file names...), so it
// can never be mistaken for UI text with a translation. The mark is invisible and removed by Tr().
std::string Verbatim(std::string_view text);

namespace detail
{
std::optional<std::string> LookupExact(std::string_view source);
std::vector<std::string> FieldSpecs(std::string_view format);
std::string Substitute(std::string_view translation, const std::vector<std::string>& values);
}  // namespace detail

// fmt::format for text that is composed in code rather than shown as a whole: uses the
// translation of `english` when there is one. Every value is formatted with its own field from
// the English string, and the results are substituted into the translation as text.
template <typename... Args>
std::string Format(fmt::format_string<Args...> english, Args&&... args)
{
  const std::string_view source(english.get().data(), english.get().size());
  const std::optional<std::string> translation = detail::LookupExact(source);
  if (!translation)
    return fmt::format(english, std::forward<Args>(args)...);

  const std::vector<std::string> specs = detail::FieldSpecs(source);
  std::vector<std::string> values;
  values.reserve(sizeof...(Args));
  size_t index = 0;
  (
      [&] {
        values.push_back(index < specs.size() ? fmt::format(fmt::runtime(specs[index]), args) :
                                                fmt::format("{}", args));
        ++index;
      }(),
      ...);
  return detail::Substitute(*translation, values);
}
}  // namespace SwitchTranslation
