#include "PluginEditor.h"

namespace
{
const auto bg = juce::Colour (0xff15171c);
const auto panel = juce::Colour (0xff1f232b);
const auto accent = juce::Colour (0xff4fc3a1);
const auto textDim = juce::Colour (0xff9aa3b2);
const auto errorCol = juce::Colour (0xffff7a6b);

const juce::StringArray audioExtensions { ".wav", ".aif", ".aiff", ".flac", ".mp3", ".ogg", ".m4a" };

juce::String jobUrl (const juce::String& id, const juce::String& suffix = {}) { return "/jobs/" + id + suffix; }
}

// ============================================================ MidiDragTile
void MidiDragTile::paint (juce::Graphics& g)
{
    const bool ready = file.existsAsFile();
    auto r = getLocalBounds().toFloat().reduced (1.0f);
    g.setColour (ready ? accent.withAlpha (0.18f) : panel);
    g.fillRoundedRectangle (r, 6.0f);
    g.setColour (ready ? accent : textDim.withAlpha (0.4f));
    g.drawRoundedRectangle (r, 6.0f, 1.0f);
    g.setFont (juce::FontOptions (13.0f));
    g.drawFittedText (ready ? "Drag MIDI guide into Live" : "MIDI guide (after analysis)", getLocalBounds().reduced (6), juce::Justification::centred, 2);
}

void MidiDragTile::mouseDrag (const juce::MouseEvent&)
{
    if (dragging || ! file.existsAsFile())
        return;
    dragging = true;
    juce::DragAndDropContainer::performExternalDragDropOfFiles ({ file.getFullPathName() }, false, this,
                                                                 [this] { dragging = false; });
}

// ============================================================ DropZone
void DropZone::paint (juce::Graphics& g)
{
    auto r = getLocalBounds().toFloat().reduced (1.0f);
    g.setColour (hovering ? accent.withAlpha (0.15f) : panel);
    g.fillRoundedRectangle (r, 8.0f);
    juce::Path border;
    border.addRoundedRectangle (r, 8.0f);
    juce::PathStrokeType stroke (1.5f);
    float dashes[] = { 6.0f, 4.0f };
    juce::Path dashed;
    stroke.createDashedStroke (dashed, border, dashes, 2);
    g.setColour (hovering ? accent : textDim.withAlpha (0.6f));
    g.fillPath (dashed);
    g.setFont (juce::FontOptions (15.0f));
    g.drawFittedText ("Drop a reference track here\nor click to browse", getLocalBounds(), juce::Justification::centred, 2);
}

bool DropZone::isInterestedInFileDrag (const juce::StringArray& files)
{
    for (auto& f : files)
        if (audioExtensions.contains (juce::File (f).getFileExtension().toLowerCase()))
            return true;
    return false;
}

void DropZone::filesDropped (const juce::StringArray& files, int, int)
{
    hovering = false;
    repaint();
    for (auto& f : files)
        if (audioExtensions.contains (juce::File (f).getFileExtension().toLowerCase()) && onFile)
            return onFile (juce::File (f));
}

void DropZone::mouseUp (const juce::MouseEvent&)
{
    chooser = std::make_unique<juce::FileChooser> ("Choose a reference track", juce::File(), "*.wav;*.aif;*.aiff;*.flac;*.mp3;*.ogg;*.m4a");
    chooser->launchAsync (juce::FileBrowserComponent::openMode | juce::FileBrowserComponent::canSelectFiles,
                          [this] (const juce::FileChooser& fc)
                          {
                              auto f = fc.getResult();
                              if (f.existsAsFile() && onFile)
                                  onFile (f);
                          });
}

// ============================================================ Editor
RefCoPilotEditor::RefCoPilotEditor (RefCoPilotProcessor& p) : AudioProcessorEditor (&p), processor (p)
{
    setSize (820, 640);
    setResizable (true, true);
    setResizeLimits (640, 480, 1600, 1400);

    title.setText ("RefCoPilot", juce::dontSendNotification);
    title.setFont (juce::FontOptions (22.0f, juce::Font::bold));
    title.setColour (juce::Label::textColourId, juce::Colours::white);
    addAndMakeVisible (title);

    engineStatus.setJustificationType (juce::Justification::centredRight);
    engineStatus.setFont (juce::FontOptions (13.0f));
    addAndMakeVisible (engineStatus);

    dropZone.onFile = [this] (const juce::File& f) { analyse (f.getFullPathName()); };
    addAndMakeVisible (dropZone);

    urlBox.setTextToShowWhenEmpty ("Paste a YouTube, SoundCloud or Bandcamp link (or a direct audio file link)...", textDim);
    urlBox.onReturnKey = [this] { analyseUrlButton.triggerClick(); };
    addAndMakeVisible (urlBox);

    analyseUrlButton.onClick = [this]
    {
        auto url = urlBox.getText().trim();
        if (url.startsWith ("http://") || url.startsWith ("https://"))
            analyse (url);
        else
            setStatus ("Paste a link starting with https:// (YouTube, SoundCloud, Bandcamp or an audio file).", true);
    };
    addAndMakeVisible (analyseUrlButton);

    listenButton.setClickingTogglesState (false);
    listenButton.onClick = [this] { toggleListen(); };
    addAndMakeVisible (listenButton);
    listenInfo.setFont (juce::FontOptions (12.0f));
    listenInfo.setColour (juce::Label::textColourId, textDim);
    listenInfo.setText ("Listen: play the reference into this track, then press Stop.", juce::dontSendNotification);
    addAndMakeVisible (listenInfo);

    libraryButton.onClick = [this] { chooseLibraryFolder(); };
    addAndMakeVisible (libraryButton);

    applyButton.onClick = [this] { applyToLive (false); };
    clipsButton.onClick = [this] { applyToLive (true); };
    copyButton.onClick = [this] { juce::SystemClipboard::copyTextToClipboard (report.getText()); setStatus ("Report copied."); };
    for (auto* b : { &applyButton, &clipsButton, &copyButton })
    {
        b->setEnabled (false);
        addAndMakeVisible (b);
    }
    addAndMakeVisible (midiTile);

    progressBar.setPercentageDisplay (false);
    addAndMakeVisible (progressBar);
    status.setFont (juce::FontOptions (13.0f));
    addAndMakeVisible (status);

    report.setMultiLine (true);
    report.setReadOnly (true);
    report.setScrollbarsShown (true);
    report.setCaretVisible (false);
    report.setFont (juce::FontOptions (juce::Font::getDefaultMonospacedFontName(), 13.0f, juce::Font::plain));
    report.setColour (juce::TextEditor::backgroundColourId, panel);
    report.setColour (juce::TextEditor::outlineColourId, juce::Colours::transparentBlack);
    report.setText ("1. Start the engine:  refcopilot serve\n"
                    "2. In Live: Settings > Link, Tempo & MIDI > Control Surface > RefCoPilot\n"
                    "3. Drop a reference track above, paste a YouTube/SoundCloud link, or use Listen.\n\n"
                    "RefCoPilot maps the reference's arrangement, tempo, sound design and harmonic style so you can\n"
                    "start your own track with the same vibe. It never exports the reference's stems, progression or melody.");
    addAndMakeVisible (report);

    restoreFromState();
    checkHealth();
    startTimerHz (4);
}

RefCoPilotEditor::~RefCoPilotEditor()
{
    stopTimer();
}

void RefCoPilotEditor::restoreFromState()
{
    auto saved = processor.state.getProperty ("report").toString();
    if (saved.isNotEmpty())
    {
        report.setText (saved);
        jobId = processor.state.getProperty ("jobId").toString();
        polling = false;  // a restored analysis is finished; never poll it
        auto midi = juce::File (processor.state.getProperty ("midiPath").toString());
        midiTile.setFile (midi);
        for (auto* b : { &applyButton, &clipsButton, &copyButton })
            b->setEnabled (true);
        setStatus ("Restored the last analysis from this Set.");
    }
}

void RefCoPilotEditor::paint (juce::Graphics& g)
{
    g.fillAll (bg);
}

void RefCoPilotEditor::resized()
{
    auto r = getLocalBounds().reduced (14);
    auto top = r.removeFromTop (32);
    title.setBounds (top.removeFromLeft (200));
    libraryButton.setBounds (top.removeFromRight (150).reduced (0, 3));
    top.removeFromRight (8);
    engineStatus.setBounds (top);
    r.removeFromTop (10);

    auto source = r.removeFromTop (110);
    auto right = source.removeFromRight (juce::jmax (300, source.getWidth() / 2));
    dropZone.setBounds (source.withTrimmedRight (10));
    auto urlRow = right.removeFromTop (32);
    analyseUrlButton.setBounds (urlRow.removeFromRight (110));
    urlRow.removeFromRight (6);
    urlBox.setBounds (urlRow);
    right.removeFromTop (10);
    auto listenRow = right.removeFromTop (32);
    listenButton.setBounds (listenRow.removeFromLeft (110));
    right.removeFromTop (4);
    listenInfo.setBounds (right.removeFromTop (34));

    r.removeFromTop (10);
    auto prog = r.removeFromTop (22);
    progressBar.setBounds (prog.removeFromLeft (200).reduced (0, 4));
    prog.removeFromLeft (10);
    status.setBounds (prog);

    r.removeFromTop (8);
    auto actions = r.removeFromTop (40);
    midiTile.setBounds (actions.removeFromRight (190));
    actions.removeFromRight (8);
    applyButton.setBounds (actions.removeFromLeft (220));
    actions.removeFromLeft (8);
    clipsButton.setBounds (actions.removeFromLeft (220));
    actions.removeFromLeft (8);
    copyButton.setBounds (actions.removeFromLeft (110));

    r.removeFromTop (10);
    report.setBounds (r);
}

void RefCoPilotEditor::setStatus (const juce::String& text, bool isError)
{
    status.setColour (juce::Label::textColourId, isError ? errorCol : textDim);
    status.setText (text, juce::dontSendNotification);
}

void RefCoPilotEditor::timerCallback()
{
    if (--healthCountdown <= 0)
    {
        healthCountdown = 12;  // every ~3 s
        checkHealth();
    }
    if (processor.isListening())
    {
        auto secs = (int) processor.getListenSeconds();
        listenInfo.setText (juce::String::formatted ("Recording %d:%02d   level %.0f%%", secs / 60, secs % 60,
                                                     processor.getInputLevel() * 100.0f),
                            juce::dontSendNotification);
        if (processor.getListenSeconds() >= RefCoPilotProcessor::maxListenSeconds)
            toggleListen();
    }
    if (polling && ! pollInFlight && jobId.isNotEmpty())
        pollJob();
    if (libraryJobId.isNotEmpty())
        pollLibraryJob();
}

void RefCoPilotEditor::checkHealth()
{
    juce::Component::SafePointer<RefCoPilotEditor> self (this);
    engine.get ("/health", [self] (const EngineClient::Response& r)
    {
        if (self == nullptr)
            return;
        self->engineUp = r.ok;
        juce::String text;
        juce::Colour col = errorCol;
        if (! r.ok)
            text = "Engine offline: run 'refcopilot serve'";
        else
        {
            auto live = r.body.getProperty ("live", juce::var());
            auto lib = r.body.getProperty ("library", juce::var());
            const int samples = (int) lib.getProperty ("total", 0);
            text = juce::String ("Engine ok") + (live.isObject() ? " | Live connected" : " | Live: select RefCoPilot control surface")
                   + " | " + juce::String (samples) + " samples indexed";
            col = live.isObject() ? accent : juce::Colours::orange;
        }
        self->engineStatus.setText (text, juce::dontSendNotification);
        self->engineStatus.setColour (juce::Label::textColourId, col);
    }, 1500);
}

void RefCoPilotEditor::analyse (const juce::String& source)
{
    if (! engineUp)
    {
        setStatus ("The engine isn't running. Start it with: refcopilot serve", true);
        return;
    }
    // Forget the previous job entirely before anything else, so nothing from it can
    // be shown or saved for this new analysis.
    const int seq = ++analysisSeq;
    jobId.clear();
    polling = false;
    progress = 0.0;
    midiTile.setFile ({});
    for (auto* b : { &applyButton, &clipsButton, &copyButton })
        b->setEnabled (false);
    const bool isLink = source.startsWith ("http://") || source.startsWith ("https://");
    const auto label = isLink ? source : juce::File (source).getFileName();
    report.setText ("Analysing " + label + " ...");
    setStatus ("Starting analysis...");

    juce::DynamicObject::Ptr body = new juce::DynamicObject();
    body->setProperty ("source", source);
    juce::Component::SafePointer<RefCoPilotEditor> self (this);
    engine.post ("/analyze", juce::var (body.get()), [self, seq] (const EngineClient::Response& r)
    {
        if (self == nullptr || seq != self->analysisSeq)
            return;  // the user has started another analysis since
        if (! r.ok)
        {
            self->progress = -1.0;
            return self->setStatus (r.error, true);
        }
        self->jobId = r.body.getProperty ("job_id", "").toString();
        self->polling = self->jobId.isNotEmpty();
    });
}

void RefCoPilotEditor::pollJob()
{
    juce::Component::SafePointer<RefCoPilotEditor> self (this);
    const auto polledId = jobId;
    pollInFlight = true;
    engine.get (jobUrl (polledId), [self, polledId] (const EngineClient::Response& r)
    {
        if (self == nullptr)
            return;
        self->pollInFlight = false;
        // Ignore anything that isn't about the job we're currently waiting for.
        if (! self->polling || polledId != self->jobId
            || (r.ok && r.body.getProperty ("id", "").toString() != polledId))
            return;
        if (r.status == 404)
        {
            self->polling = false;
            self->progress = -1.0;
            return self->setStatus ("The engine restarted during the analysis. Please drop the track again.", true);
        }
        if (! r.ok)
            return;  // engine busy or briefly unreachable: try again on the next tick
        auto st = r.body.getProperty ("status", "").toString();
        if (st == "error")
        {
            self->polling = false;
            self->progress = -1.0;
            self->report.setText ("Analysis failed:\n" + r.body.getProperty ("error", "unknown error").toString());
            self->setStatus (r.body.getProperty ("error", "Analysis failed").toString(), true);
            return;
        }
        self->progress = (double) r.body.getProperty ("progress", 0.0);
        self->setStatus (r.body.getProperty ("message", "").toString());
        if (st == "done")
        {
            self->polling = false;
            self->onAnalysisDone (r.body);
        }
    });
}

void RefCoPilotEditor::onAnalysisDone (const juce::var& job)
{
    progress = 1.0;
    auto text = job.getProperty ("report", "").toString();
    report.setText (text);
    processor.state.setProperty ("report", text, nullptr);
    processor.state.setProperty ("jobId", jobId, nullptr);
    for (auto* b : { &applyButton, &clipsButton, &copyButton })
        b->setEnabled (true);
    const double bpmValue = job.getProperty ("result", {}).getProperty ("tempo", {}).getProperty ("bpm", 0.0);
    auto bpm = std::fmod (bpmValue, 1.0) == 0.0 ? juce::String ((int) bpmValue) : juce::String (bpmValue, 2);
    setStatus ("Analysis done: " + bpm + " BPM. Set tempo + locators in Live, or drag the MIDI guide.");

    juce::Component::SafePointer<RefCoPilotEditor> self (this);
    const auto doneId = jobId;
    engine.post (jobUrl (doneId, "/midi"), juce::var(), [self, doneId] (const EngineClient::Response& r)
    {
        if (self == nullptr || ! r.ok || doneId != self->jobId)
            return;
        auto path = r.body.getProperty ("path", "").toString();
        self->midiTile.setFile (juce::File (path));
        self->processor.state.setProperty ("midiPath", path, nullptr);
    });
}

void RefCoPilotEditor::toggleListen()
{
    if (processor.isListening())
    {
        auto file = processor.stopListening();
        listenButton.setButtonText ("Listen");
        listenButton.setColour (juce::TextButton::buttonColourId, getLookAndFeel().findColour (juce::TextButton::buttonColourId));
        if (file == juce::File() || processor.getListenSeconds() < 20.0)
        {
            listenInfo.setText ("Too short: capture at least 20 seconds (ideally the whole track).", juce::dontSendNotification);
            return;
        }
        listenInfo.setText ("Captured " + juce::String ((int) processor.getListenSeconds()) + " s. Analysing...", juce::dontSendNotification);
        analyse (file.getFullPathName());
        return;
    }
    juce::String error;
    if (! processor.startListening (error))
    {
        setStatus (error, true);
        return;
    }
    listenButton.setButtonText ("Stop");
    listenButton.setColour (juce::TextButton::buttonColourId, errorCol.darker());
    listenInfo.setText ("Recording... play the reference from the start.", juce::dontSendNotification);
}

void RefCoPilotEditor::applyToLive (bool clips)
{
    if (jobId.isEmpty())
        return;
    juce::DynamicObject::Ptr body = new juce::DynamicObject();
    body->setProperty ("tempo", ! clips);
    body->setProperty ("locators", ! clips);
    body->setProperty ("guide_clips", clips);
    setStatus (clips ? "Adding idea clips to Live..." : "Setting tempo and locators in Live...");
    juce::Component::SafePointer<RefCoPilotEditor> self (this);
    engine.post (jobUrl (jobId, "/apply"), juce::var (body.get()), [self, clips] (const EngineClient::Response& r)
    {
        if (self == nullptr)
            return;
        if (r.status == 404)
            return self->setStatus ("The engine restarted and lost this analysis. Drop the track again.", true);
        if (! r.ok)
            return self->setStatus (r.error, true);
        if (clips)
            self->setStatus ("Added chord & melody idea tracks in Live (arrangement in Live 12.1+, else Session clips).");
        else
        {
            auto loc = r.body.getProperty ("locators", {});
            self->setStatus ("Live updated: tempo set, " + loc.getProperty ("created", 0).toString() + " locators. "
                             "Put the reference's first downbeat on bar 1 to line it up.");
        }
    }, 30000);
}

void RefCoPilotEditor::chooseLibraryFolder()
{
    libraryChooser = std::make_unique<juce::FileChooser> ("Choose a sample folder to index");
    libraryChooser->launchAsync (juce::FileBrowserComponent::openMode | juce::FileBrowserComponent::canSelectDirectories,
                                 [this] (const juce::FileChooser& fc)
                                 {
                                     auto dir = fc.getResult();
                                     if (! dir.isDirectory())
                                         return;
                                     juce::DynamicObject::Ptr body = new juce::DynamicObject();
                                     juce::Array<juce::var> folders { dir.getFullPathName() };
                                     body->setProperty ("folders", folders);
                                     juce::Component::SafePointer<RefCoPilotEditor> self (this);
                                     engine.post ("/library/index", juce::var (body.get()), [self] (const EngineClient::Response& r)
                                     {
                                         if (self == nullptr)
                                             return;
                                         if (! r.ok)
                                             return self->setStatus (r.error, true);
                                         self->libraryJobId = r.body.getProperty ("job_id", "").toString();
                                     });
                                 });
}

void RefCoPilotEditor::pollLibraryJob()
{
    juce::Component::SafePointer<RefCoPilotEditor> self (this);
    engine.get (jobUrl (libraryJobId), [self] (const EngineClient::Response& r)
    {
        if (self == nullptr || ! r.ok)
            return;
        auto st = r.body.getProperty ("status", "").toString();
        self->setStatus ("Library: " + r.body.getProperty ("message", "").toString(), st == "error");
        if (st != "done" && st != "error")
            return;
        self->libraryJobId.clear();
        if (st == "done" && self->jobId.isNotEmpty())  // refresh matches for the current reference
            self->engine.post (jobUrl (self->jobId, "/rematch"), juce::var(), [self] (const EngineClient::Response& rr)
            {
                if (self != nullptr && rr.ok)
                {
                    auto text = rr.body.getProperty ("report", "").toString();
                    self->report.setText (text);
                    self->processor.state.setProperty ("report", text, nullptr);
                }
            });
    });
}
