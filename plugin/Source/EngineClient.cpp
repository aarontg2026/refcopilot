#include "EngineClient.h"

EngineClient::EngineClient (juce::String url) : baseUrl (std::move (url)) {}

EngineClient::~EngineClient()
{
    alive->store (false);  // callbacks for in-flight requests are dropped
    pool.removeAllJobs (true, 5000);
}

void EngineClient::get (const juce::String& path, Callback cb, int timeoutMs)
{
    request (path, nullptr, std::move (cb), timeoutMs);
}

void EngineClient::post (const juce::String& path, const juce::var& json, Callback cb, int timeoutMs)
{
    auto body = juce::JSON::toString (json, true);
    request (path, &body, std::move (cb), timeoutMs);
}

void EngineClient::request (const juce::String& path, const juce::String* jsonBody, Callback cb, int timeoutMs)
{
    const bool isPost = jsonBody != nullptr;
    juce::String body = isPost ? *jsonBody : juce::String();
    auto url = juce::URL (baseUrl + path);
    auto aliveFlag = alive;

    pool.addJob ([url, body, isPost, cb = std::move (cb), timeoutMs, aliveFlag]
    {
        Response r;
        int status = 0;
        auto target = isPost ? url.withPOSTData (body) : url;
        auto options = juce::URL::InputStreamOptions (isPost ? juce::URL::ParameterHandling::inPostData
                                                             : juce::URL::ParameterHandling::inAddress)
                           .withExtraHeaders (isPost ? "Content-Type: application/json" : "")
                           .withConnectionTimeoutMs (timeoutMs)
                           .withStatusCode (&status);

        if (auto stream = target.createInputStream (options))
        {
            auto text = stream->readEntireStreamAsString();
            r.status = status;
            r.body = juce::JSON::parse (text);
            r.ok = status >= 200 && status < 300;
            if (! r.ok)
            {
                auto detail = r.body.getProperty ("detail", juce::var()).toString();
                r.error = detail.isNotEmpty() ? detail : ("Engine returned HTTP " + juce::String (status));
            }
        }
        else
        {
            r.error = "Can't reach the RefCoPilot engine. Start it with: refcopilot serve";
        }

        juce::MessageManager::callAsync ([cb, r, aliveFlag]
        {
            if (aliveFlag->load())
                cb (r);
        });
    });
}
