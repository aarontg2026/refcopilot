#pragma once

#include <juce_audio_processors/juce_audio_processors.h>
#include <juce_audio_formats/juce_audio_formats.h>

// Audio passes straight through. In Listen mode the input is also recorded to a WAV file
// that the engine analyses, so a reference playing anywhere into this track can be studied.
class RefCoPilotProcessor : public juce::AudioProcessor
{
public:
    RefCoPilotProcessor();
    ~RefCoPilotProcessor() override;

    void prepareToPlay (double sampleRate, int samplesPerBlock) override;
    void releaseResources() override;
    bool isBusesLayoutSupported (const BusesLayout& layouts) const override;
    void processBlock (juce::AudioBuffer<float>&, juce::MidiBuffer&) override;

    juce::AudioProcessorEditor* createEditor() override;
    bool hasEditor() const override { return true; }

    const juce::String getName() const override { return "RefCoPilot"; }
    bool acceptsMidi() const override { return false; }
    bool producesMidi() const override { return false; }
    double getTailLengthSeconds() const override { return 0.0; }

    int getNumPrograms() override { return 1; }
    int getCurrentProgram() override { return 0; }
    void setCurrentProgram (int) override {}
    const juce::String getProgramName (int) override { return {}; }
    void changeProgramName (int, const juce::String&) override {}

    void getStateInformation (juce::MemoryBlock& destData) override;
    void setStateInformation (const void* data, int sizeInBytes) override;

    // ----- Listen mode (message thread)
    bool startListening (juce::String& error);
    juce::File stopListening();  // returns the recorded file (empty if nothing was captured)
    bool isListening() const { return activeWriter.load() != nullptr; }
    double getListenSeconds() const { return (double) samplesRecorded.load() / juce::jmax (1.0, currentSampleRate.load()); }
    float getInputLevel() const { return inputLevel.load(); }

    // ----- Session state the editor restores when the Set is reopened
    juce::ValueTree state { "RefCoPilot" };

    static constexpr double maxListenSeconds = 12.0 * 60.0;

private:
    juce::TimeSliceThread writerThread { "RefCoPilot recorder" };
    std::unique_ptr<juce::AudioFormatWriter::ThreadedWriter> threadedWriter;
    std::atomic<juce::AudioFormatWriter::ThreadedWriter*> activeWriter { nullptr };
    juce::CriticalSection writerLock;
    juce::File recordingFile;

    std::atomic<double> currentSampleRate { 44100.0 };
    std::atomic<juce::int64> samplesRecorded { 0 };
    std::atomic<float> inputLevel { 0.0f };

    JUCE_DECLARE_NON_COPYABLE_WITH_LEAK_DETECTOR (RefCoPilotProcessor)
};
