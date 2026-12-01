# Copyright 2026 Dolphin Emulator Project
# Copyright 2026 PalindromicBreadLoaf (palindromicbreadloaf@tuta.com)
# SPDX-License-Identifier: GPL-2.0-or-later

find_path(GLM_INCLUDE_DIR glm/vec2.hpp)
if(NOT GLM_INCLUDE_DIR)
  message(FATAL_ERROR "glm not found. Install it with dkp-pacman -S switch-glm.")
endif()

if(NEZUMIIRUKA_OUNCE)
  find_program(UAM2_HOST_EXECUTABLE uam2 HINTS "${DEVKITPRO}/tools/bin" NO_CMAKE_FIND_ROOT_PATH)
  if(NOT UAM2_HOST_EXECUTABLE)
    message(FATAL_ERROR "uam2 not found.")
  endif()
  set(_nvg_shader_compiler "${UAM2_HOST_EXECUTABLE}")
  set(_nvg_shader_compiler_target)
else()
  set(_nvg_shader_compiler "${UAM_HOST_EXECUTABLE}")
  set(_nvg_shader_compiler_target uam_host)
endif()

set(_brls "${CMAKE_CURRENT_SOURCE_DIR}/borealis/library")
set(_brls_extern "${_brls}/lib/extern")

file(GLOB_RECURSE _yoga_sources CONFIGURE_DEPENDS "${_brls_extern}/yoga/yoga/*.cpp")
add_library(brls_yoga STATIC ${_yoga_sources})
target_include_directories(brls_yoga PUBLIC "${_brls_extern}/yoga")
target_compile_definitions(brls_yoga PUBLIC YG_ENABLE_EVENTS)
set_target_properties(brls_yoga PROPERTIES CXX_STANDARD 20)
dolphin_disable_warnings(brls_yoga)

add_library(brls_tinyxml2 STATIC "${_brls_extern}/tinyxml2/tinyxml2.cpp")
target_include_directories(brls_tinyxml2 PUBLIC "${_brls}/include/borealis/extern/tinyxml2")
dolphin_disable_warnings(brls_tinyxml2)

file(GLOB _brls_sources CONFIGURE_DEPENDS
  "${_brls}/lib/core/*.cpp"
  "${_brls}/lib/core/touch/*.cpp"
  "${_brls}/lib/views/*.cpp"
  "${_brls}/lib/views/cells/*.cpp"
  "${_brls}/lib/views/widgets/*.cpp"
  "${_brls}/lib/platforms/switch/*.cpp"
  "${_brls_extern}/libretro-common/compat/*.c"
  "${_brls_extern}/libretro-common/encodings/*.c"
  "${_brls_extern}/libretro-common/features/*.c"
  "${_brls_extern}/switch-libpulsar/src/*/*.c"
)
file(GLOB _brls_deko3d_sources CONFIGURE_DEPENDS
  "${_brls_extern}/nanovg/deko3d/*.cpp"
  "${_brls_extern}/nanovg/deko3d/framework/*.cpp"
)
list(APPEND _brls_sources ${_brls_deko3d_sources})
list(APPEND _brls_sources "${_brls_extern}/nanovg/nanovg.c")
# tinygltf also carries an stb_image implementation
set_source_files_properties("${_brls_extern}/nanovg/nanovg.c" PROPERTIES
  COMPILE_DEFINITIONS STB_IMAGE_STATIC)

# UI translation hooks (DolphinSwitch/TranslationSwitch.cpp). Copies of the borealis sources below
# are compiled in place of the originals, with the text they display first passed through
# brls::g_label_text_filter. The submodule itself stays untouched.
function(brls_patch_source relative)
  set(_src "${_brls}/${relative}")
  get_filename_component(_name "${relative}" NAME_WE)
  set(_out "${CMAKE_CURRENT_BINARY_DIR}/patched/${_name}.cpp")
  file(READ "${_src}" _code)
  # The remaining arguments are pairs of text to find and its replacement. ARGV<n> is used rather
  # than ARGN, which would split the C++ code at its semicolons.
  math(EXPR _last "${ARGC} - 1")
  foreach(_i RANGE 1 ${_last} 2)
    math(EXPR _j "${_i} + 1")
    set(_old "${ARGV${_i}}")
    set(_new "${ARGV${_j}}")
    string(FIND "${_code}" "${_old}" _pos)
    if(_pos EQUAL -1)
      message(FATAL_ERROR "${relative} changed; update the translation hook in "
                          "${CMAKE_CURRENT_FUNCTION_LIST_FILE}")
    endif()
    string(REPLACE "${_old}" "${_new}" _code "${_code}")
  endforeach()
  file(WRITE "${_out}.tmp" "${_code}")
  configure_file("${_out}.tmp" "${_out}" COPYONLY)
  set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${_src}")
  set(_sources ${_brls_sources})
  list(REMOVE_ITEM _sources "${_src}")
  list(APPEND _sources "${_out}")
  set(_brls_sources ${_sources} PARENT_SCOPE)
endfunction()

# Every piece of text borealis draws goes through Label::setText.
brls_patch_source(lib/views/label.cpp
  "void Label::setText(const std::string& text)\n{\n"
  [=[
std::string (*g_label_text_filter)(const std::string&) = nullptr;

void Label::setText(const std::string& unfiltered_text)
{
    const std::string text =
        g_label_text_filter ? g_label_text_filter(unfiltered_text) : unfiltered_text;
]=])

# The header and sub text of the system keyboard.
brls_patch_source(lib/platforms/switch/switch_ime.cpp
  "static SwkbdConfig createSwkbdBaseConfig("
  [=[
extern std::string (*g_label_text_filter)(const std::string&);

static SwkbdConfig createSwkbdBaseConfig(]=]
  "    swkbdConfigMakePresetDefault(&config);\n"
  [=[
    swkbdConfigMakePresetDefault(&config);
    if (g_label_text_filter)
    {
        headerText = g_label_text_filter(headerText);
        subText    = g_label_text_filter(subText);
    }
]=])

add_library(borealis STATIC ${_brls_sources})
target_include_directories(borealis PUBLIC
  "${_brls}/include"
  "${_brls}/include/borealis/extern"
  "${_brls}/include/borealis/extern/nanovg"
  "${_brls_extern}/tweeny/include"
  "${_brls_extern}/switch-libpulsar/include"
)
# glm lives in the portlibs include directory, which can also hold a newer system tinyxml2.h
# (switch-tinyxml2). Search it after the bundled headers so borealis keeps its own tinyxml2.
target_include_directories(borealis SYSTEM PUBLIC "${GLM_INCLUDE_DIR}")
target_compile_definitions(borealis PUBLIC
  BRLS_RESOURCES="romfs:/"
  HAVE_LIBNX
  SWITCH
  STBI_NO_THREAD_LOCALS
)
target_include_directories(borealis PUBLIC "${GLM_INCLUDE_DIR}")
target_compile_definitions(borealis PUBLIC BOREALIS_USE_DEKO3D)
target_link_libraries(borealis PUBLIC brls_yoga brls_tinyxml2 fmt::fmt deko3d)
set_target_properties(borealis PROPERTIES CXX_STANDARD 17)
dolphin_disable_warnings(borealis)
# Dolphin builds without exceptions, but borealis's headers catch them.
set(BOREALIS_EXCEPTIONS -fexceptions PARENT_SCOPE)
target_compile_options(borealis PRIVATE -fexceptions)

# Everything borealis reads at runtime, laid out as the NRO's romfs.
set(BOREALIS_ROMFS_DIR "${CMAKE_BINARY_DIR}/romfs" PARENT_SCOPE)
set(_romfs "${CMAKE_BINARY_DIR}/romfs")
set(_romfs_files)

set(_shader_dir "${_brls_extern}/nanovg/deko3d/shaders")
foreach(_shader fill_vsh:vert fill_fsh:frag fill_aa_fsh:frag)
  string(REPLACE ":" ";" _shader "${_shader}")
  list(GET _shader 0 _name)
  list(GET _shader 1 _stage)
  set(_out "${_romfs}/shaders/${_name}.dksh")
  add_custom_command(
    OUTPUT "${_out}"
    COMMAND "${CMAKE_COMMAND}" -E make_directory "${_romfs}/shaders"
    COMMAND "${_nvg_shader_compiler}" -s ${_stage} -o "${_out}" "${_shader_dir}/${_name}.glsl"
    DEPENDS ${_nvg_shader_compiler_target} "${_nvg_shader_compiler}" "${_shader_dir}/${_name}.glsl"
    COMMENT "Compiling NanoVG shader ${_name}"
    VERBATIM)
  list(APPEND _romfs_files "${_out}")
endforeach()

foreach(_asset
    material/MaterialIcons-Regular.ttf
    img/sys/cursor.png
    i18n/en-US/hints.json)
  set(_out "${_romfs}/${_asset}")
  add_custom_command(
    OUTPUT "${_out}"
    COMMAND "${CMAKE_COMMAND}" -E copy "${CMAKE_CURRENT_SOURCE_DIR}/borealis/resources/${_asset}"
            "${_out}"
    DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/borealis/resources/${_asset}"
    VERBATIM)
  list(APPEND _romfs_files "${_out}")
endforeach()

add_custom_target(borealis_romfs_files DEPENDS ${_romfs_files})
set(BOREALIS_ROMFS_FILES ${_romfs_files} PARENT_SCOPE)
