#pragma once

#include <juce_core/juce_core.h>
#include <juce_events/juce_events.h>

// Talks to the local RefCoPilot engine (http://127.0.0.1:8765) off the message thread.
// Callbacks are delivered on the message thread.
class EngineClient
{
public:
    struct Response
    {
        bool ok = false;      // transport worked and status was 2xx
        int status = 0;
        juce::var body;
        juce::String error;   // human-readable reason when !ok
    };
    using Callback = std::function<void (const Response&)>;

    explicit EngineClient (juce::String baseUrl = "http://127.0.0.1:8765");
    ~EngineClient();

    void get (const juce::String& path, Callback cb, int timeoutMs = 4000);
    void post (const juce::String& path, const juce::var& json, Callback cb, int timeoutMs = 15000);

    juce::String getBaseUrl() const { return baseUrl; }

private:
    void request (const juce::String& path, const juce::String* jsonBody, Callback cb, int timeoutMs);

    juce::String baseUrl;
    juce::ThreadPool pool { juce::ThreadPoolOptions{}.withNumberOfThreads (2) };
    std::shared_ptr<std::atomic<bool>> alive = std::make_shared<std::atomic<bool>> (true);

    JUCE_DECLARE_NON_COPYABLE_WITH_LEAK_DETECTOR (EngineClient)
};
