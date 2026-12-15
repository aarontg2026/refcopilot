cmake_minimum_required(VERSION 3.22)
project(RefCoPilot VERSION 0.1.0)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

include(FetchContent)
FetchContent_Declare(
    JUCE
    GIT_REPOSITORY https://github.com/juce-framework/JUCE.git
    GIT_TAG 8.0.15
    GIT_SHALLOW ON)
FetchContent_MakeAvailable(JUCE)

# Ableton Live loads VST3 (and AU on macOS).
set(REFCOPILOT_FORMATS VST3 Standalone)
if(APPLE)
    list(APPEND REFCOPILOT_FORMATS AU)
endif()

juce_add_plugin(RefCoPilot
    COMPANY_NAME "RefCoPilot"
    PRODUCT_NAME "RefCoPilot"
    PLUGIN_MANUFACTURER_CODE Rfcp
    PLUGIN_CODE Rcp1
    FORMATS ${REFCOPILOT_FORMATS}
    IS_SYNTH FALSE
    NEEDS_MIDI_INPUT FALSE
    NEEDS_MIDI_OUTPUT FALSE
    COPY_PLUGIN_AFTER_BUILD FALSE
    VST3_CATEGORIES Analyzer Tools)

target_sources(RefCoPilot PRIVATE
    Source/PluginProcessor.cpp
    Source/PluginEditor.cpp
    Source/EngineClient.cpp)

target_compile_definitions(RefCoPilot PUBLIC
    JUCE_WEB_BROWSER=0
    JUCE_VST3_CAN_REPLACE_VST2=0
    JUCE_DISPLAY_SPLASH_SCREEN=0)

target_link_libraries(RefCoPilot
    PRIVATE juce::juce_audio_utils juce::juce_audio_formats
    PUBLIC juce::juce_recommended_config_flags juce::juce_recommended_lto_flags juce::juce_recommended_warning_flags)

# Linux uses libcurl for juce::URL (macOS/Windows use the OS networking stack).
if(UNIX AND NOT APPLE)
    find_package(CURL REQUIRED)
    target_link_libraries(RefCoPilot PRIVATE CURL::libcurl)
endif()
