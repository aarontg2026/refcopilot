#include "PluginProcessor.h"
#include "PluginEditor.h"

RefCoPilotProcessor::RefCoPilotProcessor()
    : AudioProcessor (BusesProperties()
                          .withInput ("Input", juce::AudioChannelSet::stereo(), true)
                          .withOutput ("Output", juce::AudioChannelSet::stereo(), true))
{
    writerThread.startThread();
}

RefCoPilotProcessor::~RefCoPilotProcessor()
{
    stopListening();
    writerThread.stopThread (2000);
}

void RefCoPilotProcessor::prepareToPlay (double sampleRate, int)
{
    currentSampleRate.store (sampleRate);
}

void RefCoPilotProcessor::releaseResources() {}

bool RefCoPilotProcessor::isBusesLayoutSupported (const BusesLayout& layouts) const
{
    const auto& out = layouts.getMainOutputChannelSet();
    if (out != juce::AudioChannelSet::mono() && out != juce::AudioChannelSet::stereo())
        return false;
    return layouts.getMainInputChannelSet() == out;
}

void RefCoPilotProcessor::processBlock (juce::AudioBuffer<float>& buffer, juce::MidiBuffer&)
{
    juce::ScopedNoDenormals noDenormals;
    const int numSamples = buffer.getNumSamples();

    float peak = 0.0f;
    for (int ch = 0; ch < buffer.getNumChannels(); ++ch)
        peak = juce::jmax (peak, buffer.getMagnitude (ch, 0, numSamples));
    inputLevel.store (juce::jmax (peak, inputLevel.load() * 0.9f));

    const juce::ScopedLock sl (writerLock);
    if (auto* w = activeWriter.load())
    {
        if (getListenSeconds() < maxListenSeconds)
        {
            w->write (buffer.getArrayOfReadPointers(), numSamples);
            samplesRecorded.fetch_add (numSamples);
        }
    }
    // Audio is passed through untouched.
}

bool RefCoPilotProcessor::startListening (juce::String& error)
{
    stopListening();

    auto dir = juce::File::getSpecialLocation (juce::File::userHomeDirectory).getChildFile (".refcopilot/listen");
    if (! dir.createDirectory())
    {
        error = "Couldn't create " + dir.getFullPathName();
        return false;
    }
    recordingFile = dir.getChildFile ("listen_" + juce::Time::getCurrentTime().formatted ("%Y%m%d_%H%M%S") + ".wav");

    auto stream = std::unique_ptr<juce::OutputStream> (recordingFile.createOutputStream());
    if (stream == nullptr)
    {
        error = "Couldn't write " + recordingFile.getFullPathName();
        return false;
    }

    const int channels = juce::jmax (1, getTotalNumInputChannels());
    juce::WavAudioFormat wav;
    auto options = juce::AudioFormatWriterOptions{}
                       .withSampleRate (currentSampleRate.load())
                       .withNumChannels (channels)
                       .withBitsPerSample (24);
    auto writer = wav.createWriterFor (stream, options);
    if (writer == nullptr)
    {
        error = "Couldn't create a WAV writer";
        return false;
    }

    samplesRecorded.store (0);
    threadedWriter = std::make_unique<juce::AudioFormatWriter::ThreadedWriter> (writer.release(), writerThread, 1 << 16);
    const juce::ScopedLock sl (writerLock);
    activeWriter.store (threadedWriter.get());
    return true;
}

juce::File RefCoPilotProcessor::stopListening()
{
    {
        const juce::ScopedLock sl (writerLock);
        activeWriter.store (nullptr);
    }
    threadedWriter.reset();  // flushes and closes the file

    auto file = recordingFile;
    recordingFile = juce::File();
    if (file.existsAsFile() && samplesRecorded.load() > 0)
        return file;
    if (file.existsAsFile())
        file.deleteFile();
    return {};
}

void RefCoPilotProcessor::getStateInformation (juce::MemoryBlock& destData)
{
    if (auto xml = state.createXml())
        copyXmlToBinary (*xml, destData);
}

void RefCoPilotProcessor::setStateInformation (const void* data, int sizeInBytes)
{
    if (auto xml = getXmlFromBinary (data, sizeInBytes))
        state = juce::ValueTree::fromXml (*xml);
}

juce::AudioProcessorEditor* RefCoPilotProcessor::createEditor()
{
    return new RefCoPilotEditor (*this);
}

juce::AudioProcessor* JUCE_CALLTYPE createPluginFilter()
{
    return new RefCoPilotProcessor();
}
