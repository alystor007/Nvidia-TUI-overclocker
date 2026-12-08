import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Viewer companion for the Nvidia TUI Overclocker (alystor.gpu-oc-status).
//
// Pure mirror: reads live GPU stats + OC profile state, never writes
// anything and never escalates privileges. The TUI is the only doer —
// the handoff (stats-card footer) opens it in a terminal, where sudo
// happens.
//
// Data: gpu_stats.sh (nvidia-smi + /tmp/gpu_oc_active + profiles.json),
// polled every 3 s. Bar label is icon-only, plain foreground like the
// other bar widgets: chip idle, fire when an OC profile is applied,
// thermometer in red at or above warnTempC. Names and numbers live in
// the left-click card, never on the bar.
BarWidget {
  id: root
  moduleName: "alystor.gpu-oc-status"
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  // Keep in sync with manifest.json's version.
  readonly property string pluginVersion: "0.2.1"

  // Nerd Font md- glyphs: chip = idle, fire = OC applied,
  // thermometer_alert = thermal warn.
  readonly property string glyphChip: "󰘚"
  readonly property string glyphFire: "󰈸"
  readonly property string glyphWarn: "󰸁"

  // Warn glyph swaps in at or above this temperature, °C.
  readonly property int warnTempC: 83

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  // --- Live state, populated by gpu_stats.sh through statsProc ---
  property bool hasStats: false
  property string gpuName: ""
  property real gpuTemp: 0
  property real gpuUtil: 0
  property real gpuMemUtil: 0
  property real gpuFan: 0
  property real gpuPower: 0
  property real gpuPowerLimit: 0
  property real gpuClockGfx: 0
  property real gpuClockMem: 0
  property real gpuMemUsed: 0
  property real gpuMemTotal: 0
  property string appliedProfile: ""
  property string selectedProfile: ""
  property string tuiScript: ""

  // --- Popups: mutually exclusive. Both cards carry owner: root, so an
  // outside-click dismissal routes through PopupCard.close() -> root.close()
  // and both flags clear together. ---
  property bool statsPopupOpen: false
  property bool menuPopupOpen: false

  function close() {
    statsPopupOpen = false
    menuPopupOpen = false
  }

  function fmt(value, decimals) {
    return isFinite(value) ? Commons.I18n.formatNumber(value, decimals) : "—"
  }

  // Defense in depth: file-sourced profile names get markup characters
  // neutralized and length-capped before they can reach any Text.
  function sanitizeName(raw) {
    return String(raw || "").replace(/[<>&]/g, "").slice(0, 40)
  }

  function openTui() {
    if (!tuiScript || !bar) return
    bar.run("xdg-terminal-exec -e sudo python3 " + tuiScript)
  }

  // Filesystem path of the collector beside this QML file. Plugin files can
  // resolve under file:// (look tool) or qs:// (running shell) — strip either
  // scheme so the result works as a Process argv[0].
  readonly property string statsScript:
    Qt.resolvedUrl("gpu_stats.sh").toString().replace(/^(file|qs):\/\//, "")

  readonly property string ocStateText: {
    if (appliedProfile !== "" && selectedProfile === appliedProfile)
      return strings.t("stats.ocApplied").arg(appliedProfile)
    if (appliedProfile !== "" && selectedProfile !== "")
      return strings.t("stats.ocAppliedSelected").arg(appliedProfile).arg(selectedProfile)
    if (selectedProfile !== "")
      return strings.t("stats.ocNoneSelected").arg(selectedProfile)
    return strings.t("stats.ocNone")
  }

  // Icon-only label: the glyph alone carries the state, plain color.
  readonly property string barLabelText: {
    if (!hasStats) return glyphChip
    if (gpuTemp >= warnTempC) return glyphWarn
    if (appliedProfile !== "") return glyphFire
    return glyphChip
  }

  // True when the thermal warn glyph is on screen; drives the red.
  readonly property bool thermalWarn: hasStats && gpuTemp >= warnTempC

  function ingest(text) {
    var line = String(text || "").trim()
    if (!line) return
    var f = line.split("|")
    if (f.length < 14) return
    gpuName = sanitizeName(f[0])
    gpuTemp = parseFloat(f[1])
    gpuUtil = parseFloat(f[2])
    gpuMemUtil = parseFloat(f[3])
    gpuFan = parseFloat(f[4])
    gpuPower = parseFloat(f[5])
    gpuPowerLimit = parseFloat(f[6])
    gpuClockGfx = parseFloat(f[7])
    gpuClockMem = parseFloat(f[8])
    gpuMemUsed = parseFloat(f[9])
    gpuMemTotal = parseFloat(f[10])
    appliedProfile = sanitizeName(f[11])
    selectedProfile = sanitizeName(f[12])
    tuiScript = f[13]
    hasStats = true
  }

  // --- Polling: the shell's own services (remote-session) pattern — a Timer
  // calls refresh(); a tick landing while the probe is still winding down is
  // remembered as pending and re-issued from onExited, so no request drops. ---
  property bool refreshPending: false

  function refresh() {
    if (statsProc.running) {
      refreshPending = true
      return
    }
    refreshPending = false
    statsProc.running = true
  }

  Timer {
    interval: 3000
    repeat: true
    running: true
    onTriggered: root.refresh()
  }

  Component.onCompleted: root.refresh()

  Process {
    id: statsProc
    command: [root.statsScript]
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: root.ingest(text)
    }
    onExited: function() {
      if (root.refreshPending) Qt.callLater(root.refresh)
    }
  }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: root.barLabelText
    tooltipText: strings.t("tooltip")
    // Plain foreground like the other bar widgets. The thermal warn is
    // the one exception: the glyph goes red at warnTempC and above.
    foreground: root.thermalWarn ? "#e05555"
                                 : (root.bar ? root.bar.barForeground : Commons.Color.foreground)

    onPressed: function(b) {
      if (b === Qt.LeftButton) {
        root.menuPopupOpen = false
        root.statsPopupOpen = !root.statsPopupOpen
      } else if (b === Qt.RightButton) {
        root.statsPopupOpen = false
        root.menuPopupOpen = !root.menuPopupOpen
      }
    }
  }

  // One row of a stats card: dimmed label on the left, value on the right.
  component StatRow: Row {
    required property string label
    required property string value
    spacing: Style.space(12)

    Text {
      textFormat: Text.PlainText
      text: parent.label
      width: Style.space(84)
      color: Commons.Color.popups.text
      opacity: 0.7
      font.family: Style.font.family
      font.pixelSize: Style.font.body
    }
    Text {
      textFormat: Text.PlainText
      text: parent.value
      color: Commons.Color.popups.text
      font.family: Style.font.family
      font.pixelSize: Style.font.body
    }
  }

  // --- Left-click stats card ---
  PopupCard {
    id: statsCard
    anchorItem: root
    bar: root.bar
    owner: root
    open: root.statsPopupOpen
    contentWidth: statsCard.fittedContentWidth(Style.space(340))
    contentHeight: statsCard.fittedContentHeight(statsColumn.implicitHeight)

    Column {
      id: statsColumn
      width: parent.width
      spacing: Style.space(6)

      Text {
        textFormat: Text.PlainText
        text: strings.t("stats.title")
        color: Commons.Color.popups.text
        font.family: Style.font.family
        font.pixelSize: Style.font.subtitle
        font.bold: true
      }

      Text {
        visible: !root.hasStats
        textFormat: Text.PlainText
        text: strings.t("stats.unavailable")
        color: Commons.Color.popups.text
        font.family: Style.font.family
        font.pixelSize: Style.font.body
      }

      StatRow { visible: root.hasStats; label: strings.t("stats.gpu"); value: root.gpuName }
      StatRow { visible: root.hasStats; label: strings.t("stats.temp"); value: root.fmt(root.gpuTemp, 0) + "°C" }
      StatRow { visible: root.hasStats; label: strings.t("stats.fan"); value: root.fmt(root.gpuFan, 0) + "%" }
      StatRow {
        visible: root.hasStats
        label: strings.t("stats.load")
        value: strings.t("stats.loadValue").arg(root.fmt(root.gpuUtil, 0)).arg(root.fmt(root.gpuMemUtil, 0))
      }
      StatRow {
        visible: root.hasStats
        label: strings.t("stats.clocks")
        value: strings.t("stats.clocksValue").arg(root.fmt(root.gpuClockGfx, 0)).arg(root.fmt(root.gpuClockMem, 0))
      }
      StatRow {
        visible: root.hasStats
        label: strings.t("stats.power")
        value: strings.t("stats.powerValue").arg(root.fmt(root.gpuPower, 1)).arg(root.fmt(root.gpuPowerLimit, 0))
      }
      StatRow {
        visible: root.hasStats
        label: strings.t("stats.memory")
        value: strings.t("stats.memoryValue").arg(root.fmt(root.gpuMemUsed, 0)).arg(root.fmt(root.gpuMemTotal, 0))
      }
      StatRow { label: strings.t("stats.oc"); value: root.ocStateText }

      PopupMenuRow {
        visible: root.tuiScript !== ""
        text: strings.t("stats.openTui")
        onTriggered: {
          root.openTui()
          root.statsPopupOpen = false
        }
      }
    }
  }

  // --- Right-click menu ---
  PopupCard {
    id: menuCard
    anchorItem: root
    bar: root.bar
    owner: root
    open: root.menuPopupOpen
    contentWidth: menuCard.fittedContentWidth(Style.space(320))
    contentHeight: menuCard.fittedContentHeight(menuColumn.implicitHeight)

    Column {
      id: menuColumn
      width: parent.width
      spacing: Style.space(6)

      Text {
        textFormat: Text.PlainText
        text: strings.t("menu.title")
        color: Commons.Color.popups.text
        font.family: Style.font.family
        font.pixelSize: Style.font.subtitle
        font.bold: true
      }

      Text {
        textFormat: Text.PlainText
        text: "v" + root.pluginVersion
        color: Commons.Color.popups.text
        opacity: 0.7
        font.family: Style.font.family
        font.pixelSize: Style.font.body
      }

      Text {
        textFormat: Text.PlainText
        text: strings.t("menu.about")
        color: Commons.Color.popups.text
        opacity: 0.7
        width: parent.width
        wrapMode: Text.WordWrap
        font.family: Style.font.family
        font.pixelSize: Style.font.body
      }

      Rectangle {
        width: parent.width
        height: 1
        color: Commons.Color.popups.border
        opacity: 0.5
      }

      PopupMenuRow {
        text: strings.t("menu.quit")
        onTriggered: {
          root.menuPopupOpen = false
          // Disable, not remove: the widget leaves the bar, files stay.
          // Bring it back: omarchy plugin enable alystor.gpu-oc-status
          root.bar.run("omarchy plugin disable " + root.moduleName)
        }
      }
    }
  }
}