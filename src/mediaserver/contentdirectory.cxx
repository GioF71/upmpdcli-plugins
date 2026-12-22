/* Copyright (C) 2016-2023 J.F.Dockes
 *       This program is free software; you can redistribute it and/or modify
 *       it under the terms of the GNU Lesser General Public License as published by
 *       the Free Software Foundation; either version 2.1 of the License, or
 *       (at your option) any later version.
 *
 *       This program is distributed in the hope that it will be useful,
 *       but WITHOUT ANY WARRANTY; without even the implied warranty of
 *       MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 *       GNU Lesser General Public License for more details.
 *
 *       You should have received a copy of the GNU Lesser General Public License
 *       along with this program; if not, write to the
 *       Free Software Foundation, Inc.,
 *       59 Temple Place - Suite 330, Boston, MA  02111-1307, USA.
 */

// #define LOGGER_LOCAL_LOGINC 4

#include "config.h"

#include "contentdirectory.hxx"

#include <functional>
#include <utility>
#include <unordered_map>

#include "libupnpp/log.hxx"
#include "libupnpp/soaphelp.hxx"
#include "libupnpp/device/device.hxx"

#include "pathut.h"
#include "smallut.h"
#include "upmpdutils.hxx"
#include "main.hxx"
#include "cdplugins/plgwithslave.hxx"
#include "conftree.h"

using namespace std;
using namespace std::placeholders;
using namespace UPnPProvider;

static std::string autorootalias;

class ContentDirectory::Internal {
public:
    Internal(ContentDirectory *sv, MediaServer *dv)
    : service(sv), msdev(dv) {
        maybeInitConfig();
    }

    ~Internal() {
        for (auto& it : plugins) {
            delete it.second;
        }
    }

    // Start plugins which have long init so that the user has less to wait on first access
    void maybeStartSomePlugins(bool enabled);

    void maybeInitConfig() {
        if (upnphost.empty()) {
            UpnpDevice *dev;
            if (!service || !(dev = service->getDevice())) {
                LOGERR("ContentDirectory::Internal: no service or dev ??\n");
                return;
            }
            unsigned short usport;
            if (!dev->ipv4(&upnphost, &usport)) {
                LOGERR("ContentDirectory::Internal: can't get server IP\n");
                return;
            }
            upnpport = usport;
            getOptionValue("msrootalias", rootalias);
            if (rootalias.empty()) {
                // If rootalias is not set, use autorootalias which will only be
                // non-empty if there is only one plugin.
                rootalias = autorootalias;
            }
            LOGDEB("ContentDirectory: upnphost ["<< upnphost << "] upnpport [" << upnpport <<
                   "] rootalias [" << rootalias << "]\n");
        }
    }
    size_t readroot(int offs, int cnt, vector<UpSong>& out);
    
    CDPlugin *pluginFactory(const string& appname) {
        LOGDEB("ContentDirectory::pluginFactory: for " << appname << "\n");
        maybeInitConfig();
        return new PlgWithSlave(appname, service);
    }

    CDPlugin *pluginForApp(const string& appname) {
        if (appname.empty()) {
            // Can happen for, e.g. a search in root with rootalias not set
            return nullptr;
        }
        auto it = plugins.find(appname);
        if (it != plugins.end()) {
            return it->second;
        } else {
            // Check that the plugin is actually enabled, because the client could
            // have got there without browsing root (e.g. through a rootalias).
            string userkey = appname + "user";
            std::string v;
            if (!getOptionValue(userkey, v)) {
                LOGINF("ContentDirectory: " << appname << " not enabled in config.\n");
                return nullptr;
            }
            return plugins[appname] = pluginFactory(appname);
        }
    }

    ContentDirectory *service;
    MediaServer *msdev;
    unordered_map<string, CDPlugin *> plugins;
    string upnphost;
    int upnpport{0};
    string rootalias;
    uint32_t updateID{0};
    uint32_t prevUpdateID{0};
};

static const string sTpContentDirectory("urn:schemas-upnp-org:service:ContentDirectory:1");
static const string sIdContentDirectory("urn:upnp-org:serviceId:ContentDirectory");

ContentDirectory::ContentDirectory(MediaServer *dev, bool enabled)
    : UpnpService(sTpContentDirectory, sIdContentDirectory, "ContentDirectory.xml", dev),
      m(new Internal(this, dev))
{
    dev->addActionMapping(
        this, "GetSearchCapabilities",
        bind(&ContentDirectory::actGetSearchCapabilities, this, _1, _2));
    dev->addActionMapping(
        this, "GetSortCapabilities",
        bind(&ContentDirectory::actGetSortCapabilities, this, _1, _2));
    dev->addActionMapping(
        this, "GetSystemUpdateID",
        bind(&ContentDirectory::actGetSystemUpdateID, this, _1, _2));
    dev->addActionMapping(
        this, "Browse",
        bind(&ContentDirectory::actBrowse, this, _1, _2));
    dev->addActionMapping(
        this, "Search",
        bind(&ContentDirectory::actSearch, this, _1, _2));
    m->maybeStartSomePlugins(enabled);
}

ContentDirectory::~ContentDirectory()
{
    delete m;
}

bool ContentDirectory::getEventData(bool all, std::vector<std::string>& names,
                                    std::vector<std::string>& values)
{
    unordered_map<string, string> newstate;
    if (all || m->updateID != m->prevUpdateID) {
        names.push_back("SystemUpdateID");
        values.push_back(std::to_string(m->updateID));
        m->prevUpdateID = m->updateID;
    }
    return true;
}

int ContentDirectory::actGetSearchCapabilities(const SoapIncoming& sc, SoapOutgoing& data)
{
    LOGDEB("ContentDirectory::actGetSearchCapabilities: " << "\n");

    std::string out_SearchCaps("upnp:class,upnp:artist,dc:creator,upnp:album,dc:title");
    data.addarg("SearchCaps", out_SearchCaps);
    return UPNP_E_SUCCESS;
}

int ContentDirectory::actGetSortCapabilities(const SoapIncoming& sc, SoapOutgoing& data)
{
    LOGDEB("ContentDirectory::actGetSortCapabilities: " << "\n");

    std::string out_SortCaps;
    data.addarg("SortCaps", out_SortCaps);
    return UPNP_E_SUCCESS;
}

int ContentDirectory::actGetSystemUpdateID(const SoapIncoming& sc, SoapOutgoing& data)
{
    LOGDEB("ContentDirectory::actGetSystemUpdateID: " << "\n");

    std::string out_Id = std::to_string(m->updateID);
    data.addarg("Id", out_Id);
    return UPNP_E_SUCCESS;
}

static vector<UpSong> rootdir;
static bool makerootdir(bool testonly)
{
    LOGDEB1("makerootdir: testonly " << testonly << '\n');
    rootdir.clear();
    string pathplg = path_cat(g_datadir, "cdplugins");
    string reason;
    set<string> entries;
    if (!listdir(pathplg, reason, entries)) {
        LOGERR("ContentDirectory::makerootdir: can't read " << pathplg << " : " << reason << "\n");
        return false;
    }
    if (!testonly) {
        if (!path_makepath(g_npupnpwebdocroot, 0700)) {
            LOGSYSERR("makerootdir", "mkdir", g_npupnpwebdocroot);
            testonly = true;
        }
    }

    // Remember last or possibly unique plugin name. Later possibly used for
    // autorootalias.
    std::string theEntry;
    for (const auto &entry : entries) {
        if (!entry.compare("pycommon")) {
            continue;
        }
        string userkey = entry + "user";
        string autostartkey = entry + "autostart";
        std::string v;
        if (!getOptionValue(userkey, v) && !getOptionValue(autostartkey, v)) {
            LOGINF("ContentDirectory: not creating entry for " << entry <<
                   " because neither " << userkey << " nor " << autostartkey <<
                   " are defined in the configuration\n");
            continue;
        }

        if (!testonly) {
            bool iconfound = false;
            for (const auto &ext : std::vector<std::string>{".jpg", ".png"}) {
                auto iconname = entry + "-icon" + ext;
                auto srcicon = path_cat(pathplg, {entry, iconname});
                auto dsticon = path_cat(g_npupnpwebdocroot, iconname);
                LOGDEB1("makerootdir: srcicon [" << srcicon << "] dsticon [ " << dsticon << '\n');
                if (path_exists(srcicon)) {
                    iconfound = true;
                }
                if (iconfound && !path_exists(dsticon)) {
                    LOGDEB1("makerootdir: COPYING plugin icon\n");
                    copyfile(srcicon, dsticon);
                }
                if (iconfound)
                    break;
            }
            if (!iconfound) {
                LOGDEB1("makerootdir: COPYING generic icon\n");
                copyfile(path_cat(g_datadir, "icon.png"),
                         path_cat(g_npupnpwebdocroot, entry + "-icon.png"));
            }
        }

        theEntry = entry;
        // If the title parameter is not defined in the configuration,
        // we compute a title (to be displayed in the root directory)
        // from the plugin name.
        string title;
        if (!getOptionValue(entry + "title", title)) {
            title = stringtoupper((const string&)entry.substr(0, 1)) +
                entry.substr(1, entry.size() - 1);
        }
        rootdir.push_back(UpSong::container("0$" + entry + "$", "0", title));
    }

    if (rootdir.empty()) {
        // Just as a precaution. The rootdir should never be used in this case because the media
        // server will not be started.
        rootdir.push_back(UpSong::item("0$none$", "0", "No services found"));
        return false;
    } else {
        if (rootdir.size() == 1) {
            autorootalias = "0$" + theEntry + "$";
        }
        return true;
    }
}

// Note: this is called very early in init, so that the autorootalias value possibly set by our
// calling makerootdir() is certain to be set before the actual ContentDirectory is created.
bool ContentDirectory::mediaServerNeeded(bool testonly)
{
    return makerootdir(testonly);
}

// Take an object id (0$plugname$...) and extract the plugin name 
static string appForId(const string& id)
{
    string app;
    string::size_type dol0 = id.find_first_of("$");
    if (dol0 == string::npos) {
        LOGERR("ContentDirectory::appForId: bad id [" << id << "]\n");
        return string();
    } 
    string::size_type dol1 = id.find_first_of("$", dol0 + 1);
    if (dol1 == string::npos) {
        LOGERR("ContentDirectory::appForId: bad id [" << id << "]\n");
        return string();
    } 
    return id.substr(dol0 + 1, dol1 - dol0 -1);
}

// Browse the root directory (list of plugins).
// @return totalmatches
size_t ContentDirectory::Internal::readroot(int offs, int cnt, vector<UpSong>& out)
{
    //LOGDEB("readroot: offs " << offs << " cnt " << cnt << "\n");
    if (rootdir.empty()) {
        makerootdir(false);
    }

    // We could not build possible icon urls for the plugins in makerootdir
    // because the upnp host and port values are not available in there (called
    // too early). Do it now.
    // The icons are stored in the webserverdocumentroot location if this is
    // set, and must be named [plugname]-icon.jpg or [plugname]-icon.png. They
    // were created earlier in makerootdir()
    if (!g_npupnpwebdocroot.empty()) {
        for (auto &dirent : rootdir) {
            auto plugname = appForId(dirent.id);
            for (const auto &ext : std::vector<std::string>{".jpg", ".png"}) {
                auto iconname = plugname + "-icon" + ext;
                auto webiconpath = path_cat(g_npupnpwebdocroot, iconname);
                if (path_exists(webiconpath)) {
                    dirent.artUri = std::string("http://") + upnphost + ":" +
                                    std::to_string(upnpport) + "/" + iconname;
                }
            }
        }
    }
    
    out.clear();
    if (cnt <= 0)
        cnt = rootdir.size();
    
    if (offs < 0 || cnt <= 0) {
        return rootdir.size();
    }
        
    for (int i = 0; i < cnt; i++) {
        if (size_t(offs + i) < rootdir.size()) {
            out.push_back(rootdir[offs + i]);
        } else {
            break;
        }
    }
    //LOGDEB("readroot: returning " << out.size() << " entries\n");
    return rootdir.size();
}

std::string CDPluginServices::pluginRootFromObjid(const std::string& objid)
{
    auto app = appForId(objid);
    if (app.empty()) { // ??
        return "0";
    } 
    return std::string("0$") + app + "$";
}

void ContentDirectory::Internal::maybeStartSomePlugins(bool enabled)
{
    PRETEND_USE(enabled);
    // When called, we always start the stream proxy. enabled is now ignored.
    // Either we are called from main->startMediaServer->new MediaServer:
    //   - because at least one plugin is configured (enabled will be true)
    //   - or because this is required from the command line options (a bit weird but possible)
    // Or we are called from the credentials service on the first login call (lazy start). In this
    // case enabled is false.
    // If no plugin is enabled and no explicit option is set, we are not called at all. This is a
    // change from previous versions where we could be called in main with no good reason.
    // There is still a lazy start done in the plugin startups, but it only checks that the proxy is
    // running, it was started here.
    PlgWithSlave::maybeStartProxy(this->service);
    
    for (auto& entry : rootdir) {
        string app = appForId(entry.id);
        if (getBoolOptionValue(app + "autostart", false)) {
            LOGDEB0("ContentDirectory::Internal::maybeStartSomePlugins: starting " << app << "\n");
            CDPlugin *p = pluginForApp(app);
            if (p) {
                p->startInit();
            }
        }
    }
}

// Really preposterous: bubble (and maybe others) searches in root, but we can't do this. So
// memorize the last browsed object ID and use this as a replacement when root search is
// requested. Forget about multiaccess, god forbid multithreading etc. Will work in most cases
// though :)
static string last_objid;

int ContentDirectory::actBrowse(const SoapIncoming& sc, SoapOutgoing& data)
{
    bool ok = false;
    std::string in_ObjectID;
       
    ok = sc.get("ObjectID", &in_ObjectID);
    if (!ok) {
        LOGERR("ContentDirectory::actBrowse: no ObjectID in params\n");
        return UPNP_E_INVALID_PARAM;
    }
    if (!m->rootalias.empty() && in_ObjectID.find(m->rootalias) != 0) {
        in_ObjectID = m->rootalias + in_ObjectID.substr(1);
    }
    std::string in_BrowseFlag;
    ok = sc.get("BrowseFlag", &in_BrowseFlag);
    if (!ok) {
        LOGERR("ContentDirectory::actBrowse: no BrowseFlag in params\n");
        return UPNP_E_INVALID_PARAM;
    }
    std::string in_Filter;
    ok = sc.get("Filter", &in_Filter);
    if (!ok) {
        LOGERR("ContentDirectory::actBrowse: no Filter in params\n");
        return UPNP_E_INVALID_PARAM;
    }
    int in_StartingIndex;
    ok = sc.get("StartingIndex", &in_StartingIndex);
    if (!ok || in_StartingIndex < 0) {
        LOGERR("ContentDirectory::actBrowse: no or bad StartingIndex in params\n");
        return UPNP_E_INVALID_PARAM;
    }
    int in_RequestedCount;
    ok = sc.get("RequestedCount", &in_RequestedCount);
    if (!ok || in_RequestedCount < 0) {
        LOGERR("ContentDirectory::actBrowse: no or bad RequestedCount in params\n");
        return UPNP_E_INVALID_PARAM;
    }
    std::string in_SortCriteria;
    ok = sc.get("SortCriteria", &in_SortCriteria);
    if (!ok) {
        LOGERR("ContentDirectory::actBrowse: no SortCriteria in params\n");
        return UPNP_E_INVALID_PARAM;
    }

    LOGDEB("ContentDirectory::actBrowse: " << " ObjectID " << in_ObjectID <<
           " BrowseFlag " << in_BrowseFlag << " Filter " << in_Filter <<
           " StartingIndex " << in_StartingIndex <<
           " RequestedCount " << in_RequestedCount <<
           " SortCriteria " << in_SortCriteria << "\n");

    last_objid = in_ObjectID;
    
    vector<string> sortcrits;
    stringToStrings(in_SortCriteria, sortcrits);

    CDPlugin::BrowseFlag bf;
    if (!in_BrowseFlag.compare("BrowseMetadata")) {
        bf = CDPlugin::BFMeta;
    } else {
        bf = CDPlugin::BFChildren;
    }
    std::string out_Result;
    std::string out_NumberReturned;
    std::string out_TotalMatches;
    std::string out_UpdateID;

    // Go fetch
    vector<UpSong> entries;
    int totalmatches = 0;
    uint32_t updateid = 0;
    if (!in_ObjectID.compare("0")) {
        // Root directory: we do this ourselves
        if (bf == CDPlugin::BFChildren) {
            totalmatches = m->readroot(in_StartingIndex, in_RequestedCount, entries);
        } else {
            entries.push_back(UpSong::container("0", "0", ""));
            totalmatches = 1;
        }
    } else {
        // Pass off request to appropriate app, defined by 1st elt in id
        string app = appForId(in_ObjectID);
        CDPlugin *plg = m->pluginForApp(app);
        if (plg) {
            totalmatches = plg->browse(in_ObjectID, in_StartingIndex, in_RequestedCount, entries,
                                       updateid, sortcrits, bf);
            if (totalmatches < 0) {
                LOGERR("ContentDirectory::Browse: unknown or disabled app: [" << app << "]\n");
                return UPNP_E_INTERNAL_ERROR;
            }
            if (updateid) {
                LOGDEB0("ContentDirectory::Browse: got updateid " << updateid << '\n');
            }
        } else {
            LOGERR("ContentDirectory::Browse: unknown or disabled app: [" << app << "]\n");
            return UPNP_E_INVALID_PARAM;
        }
    }

    // Process and send out result
    out_NumberReturned = std::to_string(entries.size());
    out_TotalMatches = std::to_string(totalmatches);
    out_UpdateID = updateid ? std::to_string(updateid) : std::to_string(m->updateID);
    if (updateid > m->updateID)
        m->updateID = updateid;
    out_Result = headDIDL();
    for (unsigned int i = 0; i < entries.size(); i++) {
        out_Result += entries[i].didl();
    } 
    out_Result += tailDIDL();
    LOGDEB1("ContentDirectory::Browse: didl: " << out_Result << "\n");
    
    data.addarg("Result", out_Result);
    LOGDEB1("ContentDirectory::actBrowse: result [" << out_Result << "]\n");
    data.addarg("NumberReturned", out_NumberReturned);
    data.addarg("TotalMatches", out_TotalMatches);
    data.addarg("UpdateID", out_UpdateID);
    LOGDEB0("ContentDirectory::actBrowse: NumberReturned " << out_NumberReturned << " TotalMatches "
            << out_TotalMatches << " UpdateID " << out_UpdateID << "\n");
    return UPNP_E_SUCCESS;
}

int ContentDirectory::actSearch(const SoapIncoming& sc, SoapOutgoing& data)
{
    bool ok = false;
    std::string in_ContainerID;
    ok = sc.get("ContainerID", &in_ContainerID);
    if (!ok) {
        LOGERR("ContentDirectory::actSearch: no ContainerID in params\n");
        return UPNP_E_INVALID_PARAM;
    }
    if (!m->rootalias.empty() && in_ContainerID.find(m->rootalias) != 0) {
        in_ContainerID = m->rootalias + in_ContainerID.substr(1);
    }
    std::string in_SearchCriteria;
    ok = sc.get("SearchCriteria", &in_SearchCriteria);
    if (!ok) {
        LOGERR("ContentDirectory::actSearch: no SearchCriteria in params\n");
        return UPNP_E_INVALID_PARAM;
    }
    std::string in_Filter;
    ok = sc.get("Filter", &in_Filter);
    if (!ok) {
        LOGERR("ContentDirectory::actSearch: no Filter in params\n");
        return UPNP_E_INVALID_PARAM;
    }
    int in_StartingIndex;
    ok = sc.get("StartingIndex", &in_StartingIndex);
    if (!ok) {
        LOGERR("ContentDirectory::actSearch: no StartingIndex in params\n");
        return UPNP_E_INVALID_PARAM;
    }
    int in_RequestedCount;
    ok = sc.get("RequestedCount", &in_RequestedCount);
    if (!ok) {
        LOGERR("ContentDirectory::actSearch: no RequestedCount in params\n");
        return UPNP_E_INVALID_PARAM;
    }
    std::string in_SortCriteria;
    ok = sc.get("SortCriteria", &in_SortCriteria);
    if (!ok) {
        LOGERR("ContentDirectory::actSearch: no SortCriteria in params\n");
        return UPNP_E_INVALID_PARAM;
    }

    LOGDEB("ContentDirectory::actSearch: " <<
           " ContainerID " << in_ContainerID <<
           " SearchCriteria " << in_SearchCriteria <<
           " Filter " << in_Filter << " StartingIndex " << in_StartingIndex <<
           " RequestedCount " << in_RequestedCount <<
           " SortCriteria " << in_SortCriteria << "\n");

    vector<string> sortcrits;
    stringToStrings(in_SortCriteria, sortcrits);

    std::string out_Result;
    std::string out_NumberReturned = "0";
    std::string out_TotalMatches = "0";
    std::string out_UpdateID;

    // Go fetch
    vector<UpSong> entries;
    size_t totalmatches = 0;
    if (in_ContainerID == "0") {
        // Root directory: can't search in there: we don't know what plugin to pass the search to
        // (and we don't want to search all). Substitute last browsed. Yes it does break in
        // multiuser mode, and yes it's preposterous.
        in_ContainerID = pluginRootFromObjid(last_objid);
        if (in_ContainerID == "0") {
            LOGERR("ContentDirectory::actSearch: CP requested search in root and could not find "
                   "plugin from last browsed container\n");
            // Fallthrough, appForId is going to fail just below.
        } else {
            LOGINF("ContentDirectory::actSearch: CP requested search in global root: substituting "
                   "plugin root [" << in_ContainerID << "] from last browsed container\n");
        }
    }

    // Pass off request to appropriate app, defined by 1st elt in id
    string app = appForId(in_ContainerID);
    CDPlugin *plg = m->pluginForApp(app);
    if (plg) {
        totalmatches = plg->search(in_ContainerID, in_StartingIndex,
                                   in_RequestedCount, in_SearchCriteria, entries, sortcrits);
    } else {
        LOGERR("ContentDirectory::Search: unknown app: [" << app << "]\n");
        return UPNP_E_INVALID_PARAM;
    }

    // Process and send out result
    out_NumberReturned = std::to_string(entries.size());
    out_TotalMatches = std::to_string(totalmatches);
    out_UpdateID = std::to_string(m->updateID);
    out_Result = headDIDL();
    for (unsigned int i = 0; i < entries.size(); i++) {
        LOGDEB1("Search result title: " << entries[i].title << "\n");
        out_Result += entries[i].didl();
    } 
    out_Result += tailDIDL();
    
    data.addarg("Result", out_Result);
    data.addarg("NumberReturned", out_NumberReturned);
    data.addarg("TotalMatches", out_TotalMatches);
    data.addarg("UpdateID", out_UpdateID);
    LOGDEB0("ContentDirectory::actSearch: " << " SearchCriteria " << in_SearchCriteria <<
            " returns " << out_NumberReturned << " results\n");
    return UPNP_E_SUCCESS;
}

CDPlugin *ContentDirectory::getpluginforpath(const string& path)
{
    string::size_type pos, epos;
    std::string app;
    // The parameter must be an absolute path. If this is coming through HTTP the HTTP code must
    // arrange for this.
    if (path.empty() || path[0] != '/') {
        goto error;
    }
    pos = path.find_first_not_of("/");
    if (pos == string::npos) {
        goto error;
    }
    epos = path.find_first_of("/", pos);
    if (epos != string::npos) {
        app = path.substr(pos, epos - pos);
    } else {
        app = path.substr(pos);
    }
    return m->pluginForApp(app);

error:
    LOGERR("ContentDirectory::getpluginforpath: bad path [" << path << "]\n");
    return nullptr;
}

std::string ContentDirectory::getupnpaddr()
{
    return m->upnphost;
}


int ContentDirectory::getupnpport()
{
    return m->upnpport;
}

std::string ContentDirectory::getfname()
{
    return m->msdev->getfname();
}

// Note that this is not needed by ohcredentials (the slave script does not generate URLs in this
// case, and the mhttp servers listens on all addresses).
string ContentDirectory::microhttphost()
{
    string host;
    if (getOptionValue("plgmicrohttphost", host) && !host.empty()) {
        LOGDEB("ContentDirectory::microhttphost: from config:" << host << "\n");
        return host;
    }
    m->maybeInitConfig();
    return m->upnphost;
}

// Static for use needed by ohcredentials
int CDPluginServices::microhttpport()
{
    return getIntOptionValue("plgmicrohttpport", 49149);
}
