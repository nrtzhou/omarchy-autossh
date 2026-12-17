import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons

Item {
  id: root

  property var settings: ({})
  property bool opened: false

  readonly property string pluginDir: decodeURIComponent(String(Qt.resolvedUrl(".")).replace(/^file:\/\//, "")).replace(/\/$/, "")
  readonly property string helperPath: pluginDir + "/autossh_helper.py"
  readonly property int refreshIntervalSec: intSetting("refreshIntervalSec", 10, 5, 3600)

  property bool loaded: false
  property bool refreshing: false
  property bool actionRunning: false
  property var tunnels: []
  property int totalCount: 0
  property int activeCount: 0
  property int failedCount: 0
  property string configError: ""
  property string actionError: ""
  property string _tunnelsSig: ""
  property var pending: ({})
  property int _masterDesired: -1
  property var hosts: []
  property bool hostsLoaded: false
  property bool hostsLoading: false
  property int _followUpsLeft: 0
  property bool _followUpCheck: false

  property string _statusOutput: ""
  property string _statusError: ""
  property int _statusEpoch: 0
  property int _statusStartedEpoch: 0
  property bool _statusKilled: false
  property bool _refreshAgain: false
  property bool _refreshAgainFull: false
  property string _actionOutput: ""
  property string _actionError: ""
  property string _actionKind: ""
  property string _actionTunnelId: ""
  property string _hostsOutput: ""
  property bool _hostsKilled: false

  signal saveFinished(bool ok)
  signal deleteFinished(bool ok)
  signal actionFinished()

  readonly property int effectiveActive: {
    if (_masterDesired === 1) return totalCount
    if (_masterDesired === 0) return 0
    var count = 0
    for (var i = 0; i < tunnels.length; i++) {
      var tunnel = tunnels[i]
      var op = pending[tunnel.id]
      if (op === "start") count += 1
      else if (op === "stop") continue
      else if (tunnel.state === "active") count += 1
    }
    return count
  }
  readonly property bool allActive: totalCount > 0 && effectiveActive === totalCount
  readonly property bool anyActive: effectiveActive > 0
  readonly property string statusText: {
    if (configError !== "") return "Error"
    if (!loaded) return "Checking"
    if (totalCount === 0) return "No tunnels"
    return activeCount + "/" + totalCount + " running"
  }

  function setting(name, fallback) {
    var value = settings ? settings[name] : undefined
    return value === undefined || value === null ? fallback : value
  }

  function intSetting(name, fallback, min, max) {
    var n = parseInt(String(setting(name, fallback)), 10)
    if (!isFinite(n)) n = fallback
    if (n < min) n = min
    if (n > max) n = max
    return n
  }

  function cleanMessage(value) {
    var text = String(value || "").replace(/[\u0000-\u001f\u007f]/g, " ").replace(/\s+/g, " ").trim()
    return text.length > 140 ? text.substring(0, 139) + "…" : text
  }

  function clearActionError() {
    actionError = ""
  }

  function withPending(id, op) {
    var next = {}
    for (var key in pending) {
      if (key !== id) next[key] = pending[key]
    }
    if (op !== "") next[id] = op
    pending = next
  }

  function applyStatus(payload) {
    if (!payload || payload.ok !== true) {
      configError = cleanMessage(payload && payload.error ? payload.error : "Invalid status response")
      _tunnelsSig = ""
      tunnels = []
      totalCount = 0
      activeCount = 0
      failedCount = 0
      loaded = true
      return
    }
    configError = ""
    var list = payload.tunnels instanceof Array ? payload.tunnels : []
    var signature = JSON.stringify(list)
    if (signature !== _tunnelsSig) {
      _tunnelsSig = signature
      tunnels = list
    }
    var summary = payload.summary || {}
    totalCount = Number(summary.total || tunnels.length)
    activeCount = Number(summary.active || 0)
    failedCount = Number(summary.failed || 0)
    loaded = true
    if (_followUpCheck) {
      _followUpCheck = false
      var waiting = false
      for (var i = 0; i < tunnels.length; i++) {
        if (tunnels[i].state === "active" && tunnels[i].listenOk === false) { waiting = true; break }
      }
      if (waiting && _followUpsLeft > 0) {
        _followUpsLeft -= 1
        _followUpCheck = true
        followUpTimer.restart()
      } else if (!waiting) {
        _followUpsLeft = 0
      }
    }
  }

  function armFollowUp() {
    _followUpsLeft = 4
    _followUpCheck = true
  }

  function refresh(full) {
    if (full === true) armFollowUp()
    if (statusProcess.running) {
      _refreshAgain = true
      if (full === true) _refreshAgainFull = true
      return
    }
    _statusOutput = ""
    _statusError = ""
    _statusKilled = false
    _statusStartedEpoch = _statusEpoch
    refreshing = true
    statusProcess.command = ["python3", "-I", "-B", helperPath, "status"].concat(full === true ? ["--full"] : [])
    statusProcess.running = true
    statusWatchdog.restart()
  }

  function startAction(kind, args, tunnelId, op) {
    if (actionRunning) return false
    actionRunning = true
    actionError = ""
    _actionKind = kind
    _actionTunnelId = tunnelId || ""
    _actionOutput = ""
    _actionError = ""
    actionProcess.command = ["python3", "-I", "-B", helperPath].concat(args)
    actionProcess.running = true
    if (op) withPending(tunnelId, op)
    return true
  }

  function finishAction(payload, stderr) {
    var success = payload !== null && payload.ok === true
    if (success) {
      actionError = ""
      _statusEpoch += 1
      armFollowUp()
      if (payload.status) applyStatus(payload.status)
    } else {
      actionError = cleanMessage(payload && payload.error ? payload.error : (stderr || "Action failed"))
    }
    var kind = _actionKind
    var tunnelId = _actionTunnelId
    _actionKind = ""
    _actionTunnelId = ""
    if (tunnelId !== "") withPending(tunnelId, "")
    if (kind === "all") _masterDesired = -1
    actionRunning = false
    if (kind === "save") saveFinished(success)
    else if (kind === "delete") deleteFinished(success)
    else actionFinished()
    if (success && payload && !payload.status) refresh(false)
  }

  function action(id, op) {
    if (!id || actionRunning) return
    if (!startAction("action", ["action", id, op], id, op)) withPending(id, "")
  }

  function toggleTunnel(tunnel) {
    if (!tunnel) return
    action(tunnel.id, tunnel.state === "active" ? "stop" : "start")
  }

  function restartTunnel(tunnel) {
    if (tunnel) action(tunnel.id, "restart")
  }

  function saveTunnel(tunnel) {
    if (!tunnel || actionRunning) return
    startAction("save", ["save", JSON.stringify(tunnel)], tunnel.id || "", "")
  }

  function deleteTunnel(id) {
    if (!id || actionRunning) return
    startAction("delete", ["delete", id], id, "")
  }

  function allAction(op) {
    if (actionRunning) return
    _masterDesired = op === "start" ? 1 : 0
    if (!startAction("all", ["all", op], "", op)) _masterDesired = -1
  }

  function toggleMaster() {
    if (actionRunning) return
    allAction(allActive ? "stop" : "start")
  }

  function loadHosts(force) {
    if (hostsProcess.running) return
    if (hostsLoaded && force !== true) return
    hostsLoading = true
    _hostsOutput = ""
    _hostsKilled = false
    hostsProcess.command = ["python3", "-I", "-B", helperPath, "hosts"]
    hostsProcess.running = true
    hostsWatchdog.restart()
  }

  onOpenedChanged: if (opened) refresh(true)

  Timer {
    id: followUpTimer
    interval: 1500
    repeat: false
    onTriggered: {
      root._followUpCheck = true
      root.refresh(false)
    }
  }

  Timer {
    id: refreshTimer
    interval: root.refreshIntervalSec * 1000
    repeat: true
    running: true
    triggeredOnStart: true
    onTriggered: root.refresh(false)
  }

  Timer {
    id: statusWatchdog
    interval: 15000
    repeat: false
    onTriggered: {
      if (!statusProcess.running) return
      root._statusKilled = true
      statusProcess.running = false
      root.refreshing = false
      if (!root.loaded) {
        root.loaded = true
        root.configError = root.cleanMessage("Status check timed out")
      }
    }
  }

  Timer {
    id: hostsWatchdog
    interval: 20000
    repeat: false
    onTriggered: {
      if (!hostsProcess.running) return
      root._hostsKilled = true
      hostsProcess.running = false
      root.hostsLoading = false
      root.hostsLoaded = true
    }
  }

  Process {
    id: statusProcess
    running: false
    command: []
    stdout: StdioCollector { id: statusStdout; waitForEnd: true; onStreamFinished: root._statusOutput = text }
    stderr: StdioCollector { id: statusStderr; waitForEnd: true; onStreamFinished: root._statusError = text }
    onExited: function(exitCode) {
      if (root._statusKilled) {
        root._statusKilled = false
        root.refreshing = false
        return
      }
      statusWatchdog.stop()
      var out = String(statusStdout.text || root._statusOutput || "")
      var err = String(statusStderr.text || root._statusError || "")
      var payload = null
      try { payload = JSON.parse(out) } catch (e) { payload = null }
      if (root._statusStartedEpoch === root._statusEpoch) {
        if (payload === null) {
          root.loaded = true
          root.configError = root.cleanMessage(err || "Invalid helper output")
        } else {
          root.applyStatus(payload)
        }
      }
      root.refreshing = false
      if (root._refreshAgain) {
        var full = root._refreshAgainFull
        root._refreshAgain = false
        root._refreshAgainFull = false
        root.refresh(full)
      }
    }
  }

  Process {
    id: actionProcess
    running: false
    command: []
    stdout: StdioCollector { id: actionStdout; waitForEnd: true; onStreamFinished: root._actionOutput = text }
    stderr: StdioCollector { id: actionStderr; waitForEnd: true; onStreamFinished: root._actionError = text }
    onExited: function(exitCode) {
      var out = String(actionStdout.text || root._actionOutput || "")
      var err = String(actionStderr.text || root._actionError || "")
      var payload = null
      try { payload = JSON.parse(out) } catch (e) { payload = null }
      if (payload === null && exitCode !== 0 && err === "") err = "Helper exited with code " + exitCode
      root.finishAction(payload, err)
    }
  }

  Process {
    id: hostsProcess
    running: false
    command: []
    stdout: StdioCollector { id: hostsStdout; waitForEnd: true; onStreamFinished: root._hostsOutput = text }
    stderr: StdioCollector { id: hostsStderr; waitForEnd: true; onStreamFinished: {} }
    onExited: function(exitCode) {
      if (root._hostsKilled) {
        root._hostsKilled = false
        return
      }
      hostsWatchdog.stop()
      root.hostsLoading = false
      root.hostsLoaded = true
      var out = String(hostsStdout.text || root._hostsOutput || "")
      var payload = null
      try { payload = JSON.parse(out) } catch (e) { payload = null }
      root.hosts = payload && payload.ok === true && payload.hosts instanceof Array ? payload.hosts : []
    }
  }
}
