#pragma once

#include <juce_audio_processors/juce_audio_processors.h>
#include <juce_gui_basics/juce_gui_basics.h>
#include "EngineClient.h"
#include "PluginProcessor.h"

// A file you can drag out of the plugin onto Live's arrangement.
class MidiDragTile : public juce::Component
{
public:
    void setFile (juce::File f) { file = std::move (f); repaint(); }
    void paint (juce::Graphics&) override;
    void mouseDrag (const juce::MouseEvent&) override;
    void mouseUp (const juce::MouseEvent&) override { dragging = false; }

private:
    juce::File file;
    bool dragging = false;
};

class DropZone : public juce::Component, public juce::FileDragAndDropTarget
{
public:
    std::function<void (const juce::File&)> onFile;
    void paint (juce::Graphics&) override;
    bool isInterestedInFileDrag (const juce::StringArray& files) override;
    void filesDropped (const juce::StringArray& files, int, int) override;
    void fileDragEnter (const juce::StringArray&, int, int) override { hovering = true; repaint(); }
    void fileDragExit (const juce::StringArray&) override { hovering = false; repaint(); }
    void mouseUp (const juce::MouseEvent&) override;

private:
    bool hovering = false;
    std::unique_ptr<juce::FileChooser> chooser;
};

class RefCoPilotEditor : public juce::AudioProcessorEditor, private juce::Timer
{
public:
    explicit RefCoPilotEditor (RefCoPilotProcessor&);
    ~RefCoPilotEditor() override;

    void paint (juce::Graphics&) override;
    void resized() override;

private:
    void timerCallback() override;
    void checkHealth();
    void analyse (const juce::String& source);
    void pollJob();
    void onAnalysisDone (const juce::var& job);
    void toggleListen();
    void applyToLive (bool clips);
    void chooseLibraryFolder();
    void pollLibraryJob();
    void setStatus (const juce::String& text, bool isError = false);
    void restoreFromState();

    RefCoPilotProcessor& processor;
    EngineClient engine;

    juce::Label title, engineStatus, status, listenInfo;
    DropZone dropZone;
    juce::TextEditor urlBox;
    juce::TextButton analyseUrlButton { "Analyze link" };
    juce::TextButton listenButton { "Listen" };
    juce::TextButton libraryButton { "Sample library..." };
    juce::TextButton applyButton { "Set tempo + locators in Live" };
    juce::TextButton clipsButton { "Add chord & melody idea clips" };
    juce::TextButton copyButton { "Copy report" };
    MidiDragTile midiTile;
    double progress = 0.0;
    juce::ProgressBar progressBar { progress };
    juce::TextEditor report;

    // Analysis job tracking. Only the job we started last is ever polled or displayed:
    // responses for any other job (an earlier one, or a restored one) are ignored.
    juce::String jobId, libraryJobId;
    bool polling = false;        // jobId is running in the engine and should be polled
    bool pollInFlight = false;   // don't stack requests if the engine is slow to answer
    int analysisSeq = 0;         // bumps on every new analysis; stale /analyze replies are dropped
    bool engineUp = false;
    int healthCountdown = 0;
    std::unique_ptr<juce::FileChooser> libraryChooser;

    JUCE_DECLARE_NON_COPYABLE_WITH_LEAK_DETECTOR (RefCoPilotEditor)
};
