// Copyright 2026 Dolphin Emulator Project
// SPDX-License-Identifier: GPL-2.0-or-later

#include "DolphinSwitch/TranslationSwitch.h"

#include <algorithm>
#include <cctype>
#include <memory>
#include <mutex>
#include <string>
#include <unordered_map>
#include <utility>
#include <vector>

#include <switch.h>

#include <imgui.h>

#include "Common/CommonPaths.h"
#include "Common/Config/Config.h"
#include "Common/FileUtil.h"
#include "Common/Logging/Log.h"
#include "DolphinSwitch/SettingsSwitch.h"
#include "VideoCommon/OnScreenDisplay.h"
#include "VideoCommon/OnScreenUI.h"

namespace brls
{
// Defined in the patched copy of borealis's label.cpp (Externals/borealis/CMakeLists.txt).
extern std::string (*g_label_text_filter)(const std::string&);
}  // namespace brls

namespace SwitchTranslation
{
namespace
{
// U+2061 FUNCTION APPLICATION: invisible, and never part of real titles or file names.
constexpr std::string_view VERBATIM_MARK = "\xE2\x81\xA1";

// Patterns whose literal text has fewer letters than this only match when every captured value
// is free of letters (counts, sizes, percentages...), unless the table entry says otherwise.
// Short patterns like "{} on" would otherwise rewrite unrelated text such as cheat names.
constexpr size_t MIN_LETTERS_FOR_TEXT_CAPTURES = 6;

constexpr int MAX_DEPTH = 3;

struct Pattern
{
  std::vector<std::string> literals;  // one more than the number of fields
  std::string translation;
  size_t literal_size = 0;
  bool text_captures = false;
};

struct Table
{
  std::unordered_map<std::string, std::string> exact;
  std::vector<Pattern> patterns;
};

std::mutex s_mutex;
std::shared_ptr<const Table> s_table;

std::shared_ptr<const Table> GetTable()
{
  std::lock_guard lock(s_mutex);
  return s_table;
}

std::string Unescape(std::string_view text)
{
  std::string out;
  out.reserve(text.size());
  for (size_t i = 0; i < text.size(); ++i)
  {
    if (text[i] == '\\' && i + 1 < text.size())
    {
      const char next = text[i + 1];
      if (next == 'n' || next == 't' || next == '\\')
      {
        out += next == 'n' ? '\n' : next == 't' ? '\t' : '\\';
        ++i;
        continue;
      }
    }
    out += text[i];
  }
  return out;
}

bool HasLetter(std::string_view text)
{
  return std::ranges::any_of(text, [](char c) {
    return std::isalpha(static_cast<unsigned char>(c)) != 0 ||
           (static_cast<unsigned char>(c) & 0x80);
  });
}

bool HasAsciiLetter(std::string_view text)
{
  return std::ranges::any_of(
      text, [](char c) { return std::isalpha(static_cast<unsigned char>(c)) != 0; });
}

size_t CountLetters(std::string_view text)
{
  return static_cast<size_t>(std::ranges::count_if(
      text, [](char c) { return std::isalpha(static_cast<unsigned char>(c)) != 0; }));
}

// Splits an fmt format string into its literal parts. Returns false when it holds no fields.
bool SplitFields(std::string_view format, std::vector<std::string>* literals,
                 std::vector<std::string>* fields)
{
  std::string current;
  bool any = false;
  for (size_t i = 0; i < format.size(); ++i)
  {
    const char c = format[i];
    if ((c == '{' || c == '}') && i + 1 < format.size() && format[i + 1] == c)
    {
      current += c;
      ++i;
      continue;
    }
    if (c == '{')
    {
      const size_t end = format.find_first_of("{}", i + 1);
      if (end != std::string_view::npos && format[end] == '}')
      {
        if (literals)
          literals->push_back(std::move(current));
        if (fields)
          fields->emplace_back(format.substr(i, end - i + 1));
        current.clear();
        i = end;
        any = true;
        continue;
      }
    }
    current += c;
  }
  if (literals)
    literals->push_back(std::move(current));
  return any;
}

void AddEntry(Table& table, std::string source, std::string translation, std::string_view note)
{
  std::vector<std::string> literals;
  if (SplitFields(source, &literals, nullptr))
  {
    Pattern pattern;
    size_t letters = 0;
    for (const std::string& literal : literals)
    {
      pattern.literal_size += literal.size();
      letters += CountLetters(literal);
    }
    // The note can force either way: "text" lets a short pattern capture text, "number" keeps
    // a long one to numbers (so "Wii Remote {}" cannot swallow "Wii Remote profiles").
    pattern.text_captures =
        note.find("number") == std::string_view::npos &&
        (letters >= MIN_LETTERS_FOR_TEXT_CAPTURES || note.find("text") != std::string_view::npos);
    pattern.literals = std::move(literals);
    pattern.translation = translation;
    if (pattern.literal_size != 0)
    {
      std::erase_if(table.patterns,
                    [&](const Pattern& p) { return p.literals == pattern.literals; });
      table.patterns.push_back(std::move(pattern));
    }
  }
  table.exact.insert_or_assign(std::move(source), std::move(translation));
}

bool LoadFile(Table& table, const std::string& path)
{
  std::string contents;
  if (!File::ReadFileToString(path, contents))
    return false;

  size_t entries = 0;
  size_t start = 0;
  while (start < contents.size())
  {
    size_t end = contents.find('\n', start);
    if (end == std::string::npos)
      end = contents.size();
    std::string_view line(contents.data() + start, end - start);
    start = end + 1;

    if (!line.empty() && line.back() == '\r')
      line.remove_suffix(1);
    if (line.starts_with("\xEF\xBB\xBF"))
      line.remove_prefix(3);
    if (line.empty() || line.front() == '#')
      continue;

    std::vector<std::string_view> columns;
    size_t column_start = 0;
    while (true)
    {
      const size_t tab = line.find('\t', column_start);
      columns.push_back(line.substr(column_start, tab == std::string_view::npos ?
                                                      std::string_view::npos :
                                                      tab - column_start));
      if (tab == std::string_view::npos)
        break;
      column_start = tab + 1;
    }
    if (columns.size() < 3 || columns[1].empty() || columns[2].empty())
      continue;

    AddEntry(table, Unescape(columns[1]), Unescape(columns[2]),
             columns.size() > 3 ? columns[3] : std::string_view{});
    ++entries;
  }

  NOTICE_LOG_FMT(COMMON, "Loaded {} UI translations from {}", entries, path);
  return true;
}

std::shared_ptr<const Table> LoadTable(std::string_view language)
{
  if (language.empty() || language == LANGUAGE_ENGLISH)
    return nullptr;

  auto table = std::make_shared<Table>();
  const std::string name = std::string(language) + ".tsv";
  bool loaded = LoadFile(*table, "romfs:/translations/" + name);
  // Entries in the SD card copy replace the built-in ones, so it can hold just the changes.
  loaded |= LoadFile(*table, File::GetUserPath(D_USER_IDX) + "Translations" DIR_SEP + name);
  if (!loaded)
  {
    WARN_LOG_FMT(COMMON, "No UI translation table for language {}", language);
    return nullptr;
  }

  std::ranges::stable_sort(table->patterns, [](const Pattern& a, const Pattern& b) {
    return a.literal_size > b.literal_size;
  });
  return table;
}

std::string StripMarks(std::string_view text)
{
  std::string out(text);
  for (size_t pos = out.find(VERBATIM_MARK); pos != std::string::npos;
       pos = out.find(VERBATIM_MARK, pos))
  {
    out.erase(pos, VERBATIM_MARK.size());
  }
  return out;
}

// Matches text against literals[index..] starting at `pos`, filling `captures`. Every capture is
// non-empty; the earliest occurrence of each literal is tried first.
bool MatchFrom(std::string_view text, const std::vector<std::string>& literals, size_t index,
               size_t pos, std::vector<std::string_view>& captures)
{
  if (index == literals.size() - 1)
  {
    const std::string& last = literals.back();
    if (text.size() < pos + 1 + last.size())
      return false;
    captures.push_back(text.substr(pos, text.size() - last.size() - pos));
    return true;
  }

  const std::string& literal = literals[index];
  for (size_t found = text.find(literal, pos + 1); found != std::string_view::npos;
       found = text.find(literal, found + 1))
  {
    captures.push_back(text.substr(pos, found - pos));
    if (MatchFrom(text, literals, index + 1, found + literal.size(), captures))
      return true;
    captures.pop_back();
    if (literal.empty())
      break;
  }
  return false;
}

std::string Translate(const Table& table, std::string_view text, int depth);

std::optional<std::string> MatchPattern(const Table& table, const Pattern& pattern,
                                        std::string_view text, int depth)
{
  const std::string& first = pattern.literals.front();
  const std::string& last = pattern.literals.back();
  if (text.size() < first.size() + last.size() + pattern.literals.size() - 1 ||
      !text.starts_with(first) || !text.ends_with(last))
  {
    return std::nullopt;
  }

  std::vector<std::string_view> captures;
  if (!MatchFrom(text.substr(0, text.size()), pattern.literals, 1, first.size(), captures))
    return std::nullopt;

  if (!pattern.text_captures &&
      std::ranges::any_of(captures, [](std::string_view capture) { return HasLetter(capture); }))
  {
    return std::nullopt;
  }

  std::vector<std::string> values;
  values.reserve(captures.size());
  for (std::string_view capture : captures)
    values.push_back(Translate(table, capture, depth + 1));
  return detail::Substitute(pattern.translation, values);
}

std::string Translate(const Table& table, std::string_view text, int depth)
{
  if (!HasAsciiLetter(text) || depth > MAX_DEPTH)
    return std::string(text);

  if (const auto it = table.exact.find(std::string(text)); it != table.exact.end())
    return it->second;

  for (const Pattern& pattern : table.patterns)
  {
    if (std::optional<std::string> translated = MatchPattern(table, pattern, text, depth))
      return std::move(*translated);
  }
  return std::string(text);
}

std::string FilterLabelText(const std::string& text)
{
  return Tr(text);
}

std::string FilterMessage(std::string message)
{
  return Tr(message);
}

void AddKoreanGlyphs(ImFontAtlas& atlas)
{
  if (!IsActive())
    return;

  if (R_FAILED(plInitialize(PlServiceType_User)))
    return;

  PlFontData font{};
  if (R_SUCCEEDED(plGetSharedFontByType(&font, PlSharedFontType_KO)))
  {
    if (atlas.Fonts.empty())
      atlas.AddFontDefault();

    // The atlas copies the font data, so the shared font does not have to stay mapped.
    ImFontConfig config;
    config.MergeMode = true;
    config.FontDataOwnedByAtlas = false;
    atlas.AddFontFromMemoryTTF(font.address, static_cast<int>(font.size), 0.0f, &config);
  }
  plExit();
}
}  // namespace

void Initialize()
{
  SetLanguage(Config::Get(Config::SWITCH_UI_LANGUAGE));

  brls::g_label_text_filter = &FilterLabelText;
  OSD::SetMessageFilter(&FilterMessage);
  VideoCommon::OnScreenUI::SetFontSetupCallback(&AddKoreanGlyphs);
}

void SetLanguage(std::string_view language)
{
  std::shared_ptr<const Table> table = LoadTable(language);
  std::lock_guard lock(s_mutex);
  s_table = std::move(table);
}

bool IsActive()
{
  return GetTable() != nullptr;
}

std::string Tr(std::string_view text)
{
  const bool verbatim = text.starts_with(VERBATIM_MARK);
  const bool marked = verbatim || text.find(VERBATIM_MARK) != std::string_view::npos;
  if (verbatim)
    return StripMarks(text);

  const std::shared_ptr<const Table> table = GetTable();
  if (!table)
    return marked ? StripMarks(text) : std::string(text);

  std::string translated = Translate(*table, text, 0);
  return marked ? StripMarks(translated) : translated;
}

std::string Verbatim(std::string_view text)
{
  std::string out(VERBATIM_MARK);
  out += text;
  return out;
}

namespace detail
{
std::optional<std::string> LookupExact(std::string_view source)
{
  const std::shared_ptr<const Table> table = GetTable();
  if (!table)
    return std::nullopt;
  const auto it = table->exact.find(std::string(source));
  if (it == table->exact.end())
    return std::nullopt;
  return it->second;
}

std::vector<std::string> FieldSpecs(std::string_view format)
{
  std::vector<std::string> fields;
  SplitFields(format, nullptr, &fields);
  return fields;
}

std::string Substitute(std::string_view translation, const std::vector<std::string>& values)
{
  std::string out;
  out.reserve(translation.size() + 16);
  size_t next = 0;
  for (size_t i = 0; i < translation.size(); ++i)
  {
    const char c = translation[i];
    if ((c == '{' || c == '}') && i + 1 < translation.size() && translation[i + 1] == c)
    {
      out += c;
      ++i;
      continue;
    }
    if (c == '{')
    {
      const size_t end = translation.find('}', i + 1);
      if (end != std::string_view::npos)
      {
        const std::string_view field = translation.substr(i + 1, end - i - 1);
        size_t index = values.size();
        if (field.empty())
          index = next++;
        else if (field.size() == 1 && field[0] >= '0' && field[0] <= '9')
          index = static_cast<size_t>(field[0] - '0');
        if (index < values.size())
        {
          out += values[index];
          i = end;
          continue;
        }
      }
    }
    out += c;
  }
  return out;
}
}  // namespace detail
}  // namespace SwitchTranslation
