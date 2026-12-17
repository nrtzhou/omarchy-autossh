import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import qs.Commons
import qs.Commons as Commons
import qs.Ui

Panel {
  id: root
  moduleName: "nrtzhou.autossh"
  ipcTarget: "nrtzhou.autossh"
  manageIpc: false

  Commons.Translations { id: tr; directory: Qt.resolvedUrl("i18n") }

  readonly property color foreground: bar ? bar.foreground : Commons.Color.foreground
  readonly property color urgent: bar ? bar.urgent : Commons.Color.urgent
  readonly property color dim: Qt.darker(foreground, 1.55)
  readonly property string fontFamily: bar ? bar.fontFamily : Style.font.family
  readonly property color hoverFill: bar ? Style.hoverFillFor(bar.foreground, Commons.Color.accent) : "transparent"
  readonly property color selectedFill: bar ? Style.selectedFillFor(bar.foreground, Commons.Color.accent) : "transparent"

  property string page: "list"
  property string editingId: ""
  property bool cursorActive: false
  property int rowIndex: 0
  property bool confirmOpen: false
  property string pendingDeleteId: ""
  property string pendingDeleteName: ""

  readonly property var rowsModel: {
    var rows = [{ kind: "master" }]
    var list = autossh.tunnels instanceof Array ? autossh.tunnels : []
    for (var i = 0; i < list.length; i++) rows.push({ kind: "tunnel", id: list[i].id })
    rows.push({ kind: "new" })
    return rows
  }
  readonly property bool allRunning: autossh.totalCount > 0 && autossh.effectiveActive === autossh.totalCount
  readonly property bool anyRunning: autossh.effectiveActive > 0
  readonly property bool anyFailed: autossh.failedCount > 0
  readonly property color barIconColor: root.allRunning ? root.barForeground : Qt.darker(root.barForeground, 1.55)
  readonly property bool iconCrossed: !root.anyRunning
  readonly property bool iconWarning: root.anyFailed
  readonly property string errorText: autossh.actionError !== "" ? autossh.actionError : autossh.configError
  readonly property string iconTooltip: {
    if (autossh.configError !== "") return tr.t("tooltip.error")
    if (autossh.totalCount === 0) return tr.t("hero.meta.empty")
    return tr.t("hero.meta.count").arg(Commons.I18n.formatNumber(autossh.effectiveActive)).arg(Commons.I18n.formatNumber(autossh.totalCount))
  }
  readonly property Item panelFlick: panel.loadedContent ? panel.loadedContent.panelFlick : null

  function tunnelById(id) {
    var list = autossh.tunnels instanceof Array ? autossh.tunnels : []
    for (var i = 0; i < list.length; i++) {
      if (String(list[i].id) === String(id)) return list[i]
    }
    return null
  }

  function currentRow() {
    if (!rowsModel || rowsModel.length === 0) return null
    var index = Math.max(0, Math.min(rowIndex, rowsModel.length - 1))
    return rowsModel[index]
  }

  function selectedTunnel() {
    var row = currentRow()
    if (!row || row.kind !== "tunnel") return null
    return tunnelById(row.id)
  }

  function ensureCursor() {
    if (!rowsModel || rowsModel.length === 0) { rowIndex = 0; return }
    if (rowIndex < 0) rowIndex = 0
    if (rowIndex >= rowsModel.length) rowIndex = rowsModel.length - 1
  }

  function setRowCursor(index) {
    if (root.page !== "list") return
    cursorActive = true
    ensureCursor()
    rowIndex = Math.max(0, Math.min(rowsModel.length - 1, index))
  }

  function setTunnelCursor(index) {
    setRowCursor(index + 1)
  }

  function moveCursor(dx, dy) {
    cursorActive = true
    ensureCursor()
    if (dy !== 0) {
      rowIndex = Math.max(0, Math.min(rowsModel.length - 1, rowIndex + dy))
      scrollRowIntoView()
    }
  }

  function scrollRowIntoView() {
    if (!panelFlick || page !== "list") return
    if (rowIndex <= 0) {
      Qt.callLater(function() { if (panelFlick) panelFlick.contentY = 0 })
      return
    }
    var item = null
    if (rowIndex <= autossh.tunnels.length) {
      var column = panel.loadedContent ? panel.loadedContent.tunnelColumn : null
      if (column && rowIndex - 1 < column.children.length) item = column.children[rowIndex - 1]
    } else {
      item = panel.loadedContent ? panel.loadedContent.newRow : null
    }
    if (!item) return
    Qt.callLater(function() {
      if (!item || !panelFlick) return
      var margin = Style.space(6)
      var point = item.mapToItem(panelFlick.contentItem, 0, 0)
      var top = point.y
      var bottom = top + item.height
      var viewTop = panelFlick.contentY
      var viewBottom = viewTop + panelFlick.height
      var maxY = Math.max(0, panelFlick.contentHeight - panelFlick.height)
      if (top < viewTop + margin) panelFlick.contentY = Math.max(0, top - margin)
      else if (bottom > viewBottom - margin) panelFlick.contentY = Math.min(maxY, bottom + margin - panelFlick.height)
    })
  }

  function forwardSummary(tunnel) {
    if (!tunnel || !(tunnel.forwards instanceof Array)) return String(tunnel ? tunnel.host : "")
    var parts = []
    for (var i = 0; i < tunnel.forwards.length && i < 3; i++) {
      var f = tunnel.forwards[i]
      if (f.type === "D") {
        parts.push("-D " + String(f.port))
      } else {
        parts.push("-" + String(f.type) + " " + (f.bind ? String(f.bind) + ":" : "") + String(f.port) + "→" + String(f.targetHost) + ":" + String(f.targetPort))
      }
    }
    if (tunnel.forwards.length > 3) parts.push("+" + String(tunnel.forwards.length - 3))
    return String(tunnel.host) + " · " + parts.join(" · ")
  }

  function activateCursor() {
    if (page !== "list") return
    cursorActive = true
    ensureCursor()
    var row = currentRow()
    if (!row) return
    if (row.kind === "master") autossh.toggleMaster()
    else if (row.kind === "new") openEditor("")
    else {
      var tunnel = tunnelById(row.id)
      if (tunnel) autossh.toggleTunnel(tunnel)
    }
  }

  function openEditor(id) {
    if (autossh.actionRunning) return
    autossh.clearActionError()
    editingId = id || ""
    page = "edit"
    cursorActive = false
    confirmOpen = false
    var flick = panelFlick
    if (flick) flick.contentY = 0
    autossh.loadHosts(false)
    Qt.callLater(focusPage)
  }

  function leaveEditor() {
    if (autossh.actionRunning) return
    page = "list"
    editingId = ""
    confirmOpen = false
    var flick = panelFlick
    if (flick) flick.contentY = 0
    Qt.callLater(focusPage)
  }

  function focusPage() {
    if (!panel.loadedContent) return
    if (page === "edit" && panel.loadedContent.editorLoader && panel.loadedContent.editorLoader.item) {
      panel.loadedContent.editorLoader.item.forceActiveFocus()
    } else {
      panel.loadedContent.forceActiveFocus()
    }
  }

  function askDelete(tunnel) {
    if (!tunnel) return
    pendingDeleteId = String(tunnel.id)
    pendingDeleteName = String(tunnel.name)
    confirmOpen = true
  }

  function cancelDelete() {
    confirmOpen = false
    pendingDeleteId = ""
    pendingDeleteName = ""
    Qt.callLater(focusPage)
  }

  function confirmDelete() {
    var id = pendingDeleteId
    confirmOpen = false
    pendingDeleteId = ""
    pendingDeleteName = ""
    if (id !== "") autossh.deleteTunnel(id)
  }

  function handleSaveFinished(ok) {
    if (!ok) {
      Qt.callLater(focusPage)
      return
    }
    page = "list"
    editingId = ""
    confirmOpen = false
    cursorActive = false
    rowIndex = 0
    Qt.callLater(focusPage)
  }

  function handleDeleteFinished(ok) {
    if (!ok) {
      Qt.callLater(focusPage)
      return
    }
    page = "list"
    editingId = ""
    confirmOpen = false
    cursorActive = false
    rowIndex = 0
    Qt.callLater(focusPage)
  }

  onRowsModelChanged: root.ensureCursor()
  onRowIndexChanged: if (root.page === "list") root.scrollRowIntoView()
  onOpenedChanged: {
    if (opened) {
      cursorActive = false
      rowIndex = 0
      page = "list"
      editingId = ""
      confirmOpen = false
      var flick = panelFlick
      if (flick) flick.contentY = 0
      Qt.callLater(focusPage)
    } else {
      page = "list"
      editingId = ""
      confirmOpen = false
      cursorActive = false
      autossh.clearActionError()
    }
  }

  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  Service {
    id: autossh
    settings: root.settings
    opened: root.opened
  }

  Connections {
    target: autossh
    function onSaveFinished(ok) { root.handleSaveFinished(ok) }
    function onDeleteFinished(ok) { root.handleDeleteFinished(ok) }
  }

  ShellIpc {
    target: root.ipcTarget
    function open(): void { root.open() }
    function close(): void { root.close() }
    function show(): void { root.open() }
    function hide(): void { root.close() }
    function toggle(): void { root.toggle() }
    function refresh(): string { autossh.refresh(true); return "ok" }
    function up(): string { autossh.allAction("start"); return "ok" }
    function down(): string { autossh.allAction("stop"); return "ok" }
    function toggleMaster(): string { autossh.toggleMaster(); return "ok" }
    function status(): string { return autossh.statusText }
  }

  BarIconButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    tooltipText: root.iconTooltip
    iconComponent: Component {
      Item {
        TunnelIcon {
          x: (parent.width - width) / 2
          y: (parent.height - height) / 2
          iconSize: button.iconSize
          color: root.barIconColor
          badgeColor: root.urgent
          crossed: root.iconCrossed
          warning: root.iconWarning
        }
      }
    }
    onPressed: function(buttonCode) {
      if (buttonCode === Qt.RightButton) autossh.toggleMaster()
      else if (buttonCode === Qt.MiddleButton) autossh.refresh(false)
      else root.toggle()
    }
  }

  KeyboardPanel {
    id: panel
    anchorItem: button
    owner: root
    bar: root.bar
    open: root.opened
    focusTarget: panel.loadedContent
    contentWidth: panel.fittedContentWidth(Style.space(400))
    contentHeight: panel.fittedContentHeight(panel.loadedContentHeight, Style.space(560))

    content: Component {
      PanelKeyCatcher {
        id: keyCatcher

        property alias panelFlick: panelFlick
        property alias tunnelColumn: tunnelColumn
        property alias newRow: newRow
        property alias confirmLayer: confirmLayer
        property alias editorLoader: editorLoader

        implicitHeight: column.implicitHeight
        anchors.fill: parent
        blocked: root.page === "edit" || confirmDialog.opened

        onMoveRequested: function(dx, dy) { if (root.page === "list") root.moveCursor(dx, dy) }
        onActivateRequested: function(modifiers) { if (root.page === "list") root.activateCursor() }
        onCloseRequested: if (root.page === "list") root.close()
        onDeleteRequested: {
          if (root.page !== "list") return
          var tunnel = root.selectedTunnel()
          if (tunnel) root.askDelete(tunnel)
        }
        onTabRequested: function(direction) { if (root.page === "list") root.switchPanel(direction) }
        onTextKey: function(text, modifiers) {
          if (root.page !== "list") return
          if (text === "n" || text === "N") root.openEditor("")
          else if (text === "e" || text === "E") {
            var tunnel = root.selectedTunnel()
            if (tunnel) root.openEditor(tunnel.id)
          } else if (text === "r") {
            autossh.refresh(true)
          } else if (text === "t" || text === "T") {
            autossh.toggleMaster()
          } else if (text === "R") {
            var selected = root.selectedTunnel()
            if (selected) autossh.restartTunnel(selected)
          }
        }

        Flickable {
          id: panelFlick
          anchors.fill: parent
          contentWidth: width
          contentHeight: column.implicitHeight
          clip: true
          boundsBehavior: Flickable.StopAtBounds
          flickableDirection: Flickable.VerticalFlick
          interactive: contentHeight > height
          ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

          Column {
            id: column
            width: panelFlick.width
            spacing: Style.space(12)

            Column {
              id: listPage
              visible: root.page === "list"
              width: parent.width
              spacing: Style.space(12)

              PanelHero {
                id: hero
                width: parent.width
                title: tr.t("hero.title")
                meta: {
                  if (autossh.configError !== "") return tr.t("tooltip.error")
                  if (!autossh.loaded) return tr.t("hero.meta.loading")
                  if (autossh.totalCount === 0) return tr.t("hero.meta.empty")
                  return tr.t("hero.meta.count").arg(Commons.I18n.formatNumber(autossh.effectiveActive)).arg(Commons.I18n.formatNumber(autossh.totalCount))
                }
                foreground: root.foreground
                fontFamily: root.fontFamily
                iconOpacity: root.anyRunning ? 1.0 : 0.5
                iconComponent: Component {
                  TunnelIcon {
                    iconSize: Style.font.display
                    color: root.allRunning || root.anyRunning ? root.foreground : root.dim
                    badgeColor: root.urgent
                    crossed: !root.anyRunning
                    warning: root.anyFailed
                  }
                }
                trailingControl: Component {
                  ToggleSwitch {
                    visible: autossh.totalCount > 0
                    checked: autossh.allActive
                    busy: autossh.actionRunning
                    hasCursor: root.cursorActive && root.page === "list" && root.rowIndex === 0
                    foreground: root.foreground
                    onHovered: function(on) { if (on && root.page === "list") root.setRowCursor(0) }
                    onToggled: autossh.toggleMaster()

                    PanelToolTip {
                      visible: parent.containsMouse
                      text: autossh.allActive ? tr.t("toggle.turnOff") : tr.t("toggle.turnOn")
                      fontFamily: root.fontFamily
                    }
                  }
                }
              }

              Text {
                textFormat: Text.PlainText
                visible: root.errorText !== ""
                width: parent.width
                text: root.errorText
                color: root.urgent
                font.family: root.fontFamily
                font.pixelSize: Style.font.bodySmall
                wrapMode: Text.WordWrap
              }

              PanelSeparator { foreground: root.foreground }

              PanelSectionHeader {
                text: tr.tn("section.tunnelsCount", autossh.totalCount).arg(Commons.I18n.formatNumber(autossh.totalCount))
                foreground: root.foreground
                fontFamily: root.fontFamily
              }

              Text {
                textFormat: Text.PlainText
                visible: autossh.loaded && autossh.configError === "" && autossh.totalCount === 0
                width: parent.width
                text: tr.t("empty.title")
                color: root.dim
                font.family: root.fontFamily
                font.pixelSize: Style.font.body
                horizontalAlignment: Text.AlignHCenter
              }

              Text {
                textFormat: Text.PlainText
                visible: autossh.loaded && autossh.configError === "" && autossh.totalCount === 0
                width: parent.width
                text: tr.t("empty.hint")
                color: root.dim
                font.family: root.fontFamily
                font.pixelSize: Style.font.bodySmall
                horizontalAlignment: Text.AlignHCenter
              }

              Column {
                id: tunnelColumn
                width: parent.width
                spacing: Style.space(6)

                Repeater {
                  model: autossh.tunnels
                  delegate: TunnelRow {
                    required property var modelData
                    required property int index
                    width: tunnelColumn.width
                    tunnel: modelData
                    rowIndex: index + 1
                  }
                }
              }

              CursorSurface {
                id: newRow
                width: parent.width
                hasCursor: root.page === "list" && root.cursorActive && root.rowIndex === autossh.totalCount + 1
                foreground: root.foreground
                fill: root.hoverFill
                currentFill: root.selectedFill
                implicitHeight: newRowContent.implicitHeight + Style.spacing.xl

                MouseArea {
                  anchors.fill: parent
                  hoverEnabled: true
                  cursorShape: Qt.PointingHandCursor
                  onEntered: root.setRowCursor(autossh.totalCount + 1)
                  onClicked: root.openEditor("")
                }

                RowLayout {
                  id: newRowContent
                  anchors.left: parent.left
                  anchors.right: parent.right
                  anchors.verticalCenter: parent.verticalCenter
                  anchors.leftMargin: Style.space(10)
                  anchors.rightMargin: Style.space(10)
                  spacing: Style.space(8)

                  Text {
                    textFormat: Text.PlainText
                    text: "󰐕"
                    color: root.dim
                    font.family: root.fontFamily
                    font.pixelSize: Style.font.body
                    Layout.alignment: Qt.AlignVCenter
                  }
                  Text {
                    textFormat: Text.PlainText
                    Layout.fillWidth: true
                    text: tr.t("action.new")
                    color: root.dim
                    font.family: root.fontFamily
                    font.pixelSize: Style.font.body
                    elide: Text.ElideRight
                  }
                  Text {
                    textFormat: Text.PlainText
                    text: "n"
                    color: root.dim
                    font.family: root.fontFamily
                    font.pixelSize: Style.font.caption
                    Layout.alignment: Qt.AlignVCenter
                  }
                }
              }
            }

            Loader {
              id: editorLoader
              visible: root.page === "edit"
              active: root.page === "edit"
              width: parent.width
              height: item ? item.implicitHeight : 0
              sourceComponent: editorComponent
              onLoaded: if (root.page === "edit" && item) Qt.callLater(function() { if (item) item.forceActiveFocus() })
            }
          }
        }

        Item {
          id: confirmLayer
          anchors.fill: parent
          visible: root.confirmOpen
          z: 10
          focus: visible

          Keys.onPressed: function(event) {
            if (confirmDialog.handleKey(event)) {
              event.accepted = true
            }
          }

          onVisibleChanged: {
            if (visible) forceActiveFocus()
            else Qt.callLater(root.focusPage)
          }

          ConfirmDialog {
            id: confirmDialog
            anchors.fill: parent
            opened: root.confirmOpen
            message: tr.t("confirm.delete").arg(root.pendingDeleteName)
            cancelText: tr.t("action.cancel")
            confirmText: tr.t("action.delete")
            foreground: root.foreground
            fontFamily: root.fontFamily
            onCanceled: root.cancelDelete()
            onConfirmed: root.confirmDelete()
          }
        }
      }
    }
  }

  Component {
    id: editorComponent
    TunnelEditor {
      service: autossh
      strings: tr
      initial: root.editingId !== "" ? root.tunnelById(root.editingId) : null
      saving: autossh.actionRunning
      externalError: autossh.actionError
      foreground: root.foreground
      urgent: root.urgent
      fontFamily: root.fontFamily
      onSaveRequested: function(tunnel) { autossh.saveTunnel(tunnel) }
      onCancelRequested: root.leaveEditor()
      onDeleteRequested: {
        var current = root.editingId !== "" ? root.tunnelById(root.editingId) : null
        if (current) root.askDelete(current)
      }
    }
  }

  component TunnelRow: CursorSurface {
    id: row
    property var tunnel: null
    property int rowIndex: 0
    readonly property string pendingOp: tunnel && autossh.pending && autossh.pending[tunnel.id] !== undefined ? String(autossh.pending[tunnel.id]) : ""
    readonly property bool pending: pendingOp !== ""
    readonly property bool effectiveActive: {
      if (!tunnel) return false
      if (pendingOp === "start") return true
      if (pendingOp === "stop") return false
      return tunnel.state === "active"
    }
    readonly property bool failed: tunnel !== null && tunnel !== undefined && tunnel.state === "failed"
    readonly property color stateColor: failed ? root.urgent : (effectiveActive ? root.foreground : root.dim)
    readonly property string stateLabel: {
      if (pendingOp === "start" || pendingOp === "restart") return tr.t("state.starting")
      if (pendingOp === "stop") return tr.t("state.stopping")
      if (!tunnel) return ""
      if (tunnel.state === "active") return tr.t("state.active")
      if (tunnel.state === "failed") return tr.t("state.failed")
      if (tunnel.state === "inactive" || tunnel.state === "deactivating") return tr.t("state.inactive")
      if (tunnel.state === "missing") return tr.t("state.missing")
      if (tunnel.state === "activating") return tr.t("state.activating")
      return tr.t("state.unknown")
    }

    hasCursor: root.page === "list" && root.cursorActive && root.rowIndex === row.rowIndex
    current: effectiveActive
    foreground: root.foreground
    fill: root.hoverFill
    currentFill: root.selectedFill
    implicitHeight: rowContent.implicitHeight + Style.spacing.xl

    MouseArea {
      anchors.fill: parent
      acceptedButtons: Qt.LeftButton
      hoverEnabled: true
      cursorShape: Qt.PointingHandCursor
      onEntered: root.setTunnelCursor(row.rowIndex - 1)
      onClicked: root.setTunnelCursor(row.rowIndex - 1)
    }

    RowLayout {
      id: rowContent
      anchors.left: parent.left
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
      anchors.leftMargin: Style.space(10)
      anchors.rightMargin: Style.space(8)
      spacing: Style.space(8)

      Rectangle {
        id: stateDot
        Layout.preferredWidth: 8
        Layout.preferredHeight: 8
        Layout.alignment: Qt.AlignVCenter
        radius: 4
        color: row.stateColor

        SequentialAnimation on opacity {
          running: row.pending && !Style.reduceMotion
          loops: Animation.Infinite
          NumberAnimation { from: 1.0; to: 0.35; duration: Style.duration(420); easing.type: Easing.InOutQuad }
          NumberAnimation { from: 0.35; to: 1.0; duration: Style.duration(420); easing.type: Easing.InOutQuad }
        }

        Connections {
          target: row
          function onPendingChanged() { if (!row.pending) stateDot.opacity = 1.0 }
        }
      }

      ColumnLayout {
        Layout.fillWidth: true
        spacing: Style.space(1)

        Text {
          textFormat: Text.PlainText
          Layout.fillWidth: true
          text: row.tunnel ? String(row.tunnel.name || "") : ""
          color: root.foreground
          font.family: root.fontFamily
          font.pixelSize: Style.font.body
          elide: Text.ElideRight
        }
        Text {
          textFormat: Text.PlainText
          Layout.fillWidth: true
          text: root.forwardSummary(row.tunnel)
          color: root.dim
          font.family: root.fontFamily
          font.pixelSize: Style.font.caption
          elide: Text.ElideRight
        }
        Text {
          textFormat: Text.PlainText
          visible: row.tunnel !== null && row.tunnel.listenOk === false && row.effectiveActive && !row.failed
          Layout.fillWidth: true
          text: tr.t("state.notListening")
          color: Commons.Color.warning
          font.family: root.fontFamily
          font.pixelSize: Style.font.caption
          elide: Text.ElideRight
        }
        Text {
          textFormat: Text.PlainText
          visible: row.failed && row.tunnel !== null && String(row.tunnel.lastError || "") !== ""
          Layout.fillWidth: true
          text: row.tunnel ? String(row.tunnel.lastError || "") : ""
          color: root.urgent
          font.family: root.fontFamily
          font.pixelSize: Style.font.caption
          elide: Text.ElideRight
        }
      }

      Text {
        textFormat: Text.PlainText
        text: row.stateLabel
        color: row.stateColor
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
        Layout.alignment: Qt.AlignVCenter
      }

      PanelActionButton {
        iconText: row.effectiveActive ? "󰏤" : "󰐊"
        tooltipText: row.effectiveActive ? tr.t("action.stop") : tr.t("action.start")
        foreground: root.foreground
        fontFamily: root.fontFamily
        enabled: !autossh.actionRunning && !row.pending && row.tunnel !== null
        Layout.alignment: Qt.AlignVCenter
        onClicked: if (row.tunnel) autossh.action(row.tunnel.id, row.effectiveActive ? "stop" : "start")
      }

      PanelActionButton {
        iconText: "󰜉"
        tooltipText: tr.t("action.restart")
        foreground: root.foreground
        fontFamily: root.fontFamily
        enabled: !autossh.actionRunning && !row.pending && row.tunnel !== null
        Layout.alignment: Qt.AlignVCenter
        onClicked: if (row.tunnel) autossh.restartTunnel(row.tunnel)
      }

      PanelActionButton {
        iconText: "󰏫"
        tooltipText: tr.t("action.edit")
        foreground: root.foreground
        fontFamily: root.fontFamily
        enabled: !autossh.actionRunning && row.tunnel !== null
        Layout.alignment: Qt.AlignVCenter
        onClicked: if (row.tunnel) root.openEditor(row.tunnel.id)
      }
    }
  }
}
