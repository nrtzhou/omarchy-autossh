import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import qs.Commons
import qs.Commons as Commons
import qs.Ui

Item {
  id: root

  property var service: null
  property var strings: null
  property var initial: null
  property bool saving: false
  property string externalError: ""
  property color foreground: Commons.Color.foreground
  property color urgent: Commons.Color.urgent
  property string fontFamily: Style.font.family
  readonly property color dim: Qt.darker(foreground, 1.55)

  property string tunnelName: ""
  property string tunnelHost: ""
  property bool autostart: true
  property var forwards: []
  property string localError: ""

  signal saveRequested(var tunnel)
  signal cancelRequested()
  signal deleteRequested()

  readonly property bool editing: initial !== null && initial !== undefined
  readonly property string displayedError: externalError !== "" ? externalError : localError

  readonly property var hostSuggestions: {
    var query = String(tunnelHost || "").trim().toLowerCase()
    var source = service && service.hosts instanceof Array ? service.hosts : []
    var result = []
    for (var i = 0; i < source.length && result.length < 5; i++) {
      var alias = String(source[i].alias || "")
      if (alias === "") continue
      if (query !== "" && alias.toLowerCase().indexOf(query) === -1) continue
      if (alias.toLowerCase() === query) continue
      result.push(source[i])
    }
    return result
  }

  width: parent ? parent.width : implicitWidth
  implicitHeight: column.implicitHeight
  focus: true

  function copyForwards() {
    var out = []
    for (var i = 0; i < forwards.length; i++) {
      var item = forwards[i]
      out.push({
        type: String(item.type || "L"),
        bind: String(item.bind || ""),
        port: String(item.port || ""),
        targetHost: String(item.targetHost || ""),
        targetPort: String(item.targetPort || "")
      })
    }
    return out
  }

  function updateField(index, key, value) {
    if (index >= 0 && index < forwards.length) forwards[index][key] = value
    localError = ""
  }

  function setForwardType(index, value) {
    var next = copyForwards()
    if (index < 0 || index >= next.length) return
    next[index].type = String(value || "L")
    forwards = next
    localError = ""
  }

  function addForward() {
    var next = copyForwards()
    next.push({ type: "L", bind: "127.0.0.1", port: "", targetHost: "", targetPort: "" })
    forwards = next
    localError = ""
  }

  function removeForward(index) {
    var next = copyForwards()
    if (index < 0 || index >= next.length) return
    next.splice(index, 1)
    forwards = next
    localError = ""
  }

  function validPort(text) {
    return /^\d+$/.test(text) && Number(text) >= 1 && Number(text) <= 65535
  }

  function submit() {
    localError = ""
    var name = String(tunnelName || "").trim()
    var host = String(tunnelHost || "").trim()
    if (name === "") { localError = strings.t("editor.error.name"); return }
    if (host === "") { localError = strings.t("editor.error.host"); return }
    if (!forwards || forwards.length === 0) { localError = strings.t("editor.error.forwards"); return }
    var out = []
    for (var i = 0; i < forwards.length; i++) {
      var source = forwards[i]
      var kind = String(source.type || "L")
      var port = String(source.port || "").trim()
      if (!validPort(port)) { localError = strings.t("editor.error.port").arg(String(i + 1)); return }
      var item = { type: kind, bind: String(source.bind || "").trim(), port: Number(port) }
      if (kind === "L" || kind === "R") {
        var targetHost = String(source.targetHost || "").trim()
        var targetPort = String(source.targetPort || "").trim()
        if (targetHost === "") { localError = strings.t("editor.error.targetHost").arg(String(i + 1)); return }
        if (!validPort(targetPort)) { localError = strings.t("editor.error.targetPort").arg(String(i + 1)); return }
        item.targetHost = targetHost
        item.targetPort = Number(targetPort)
      }
      out.push(item)
    }
    var tunnel = { name: name, host: host, autostart: autostart, forwards: out }
    if (editing && initial && initial.id) tunnel.id = String(initial.id)
    saveRequested(tunnel)
  }

  function hostDetail(entry) {
    if (!entry) return ""
    var resolved = entry.resolved
    if (!resolved && editing && initial && initial.host === entry.alias) resolved = initial.resolved || null
    if (!resolved) return ""
    var user = resolved.user ? String(resolved.user) + "@" : ""
    var hostname = resolved.hostname ? String(resolved.hostname) : ""
    var port = resolved.port ? ":" + String(resolved.port) : ""
    var text = user + hostname + port
    return text === "@" || text === "" ? "" : text
  }

  Component.onCompleted: {
    if (editing) {
      tunnelName = String(initial.name || "")
      tunnelHost = String(initial.host || "")
      autostart = initial.autostart !== false
      var list = initial.forwards instanceof Array ? initial.forwards : []
      forwards = list.map(function(item) {
        return {
          type: String(item.type || "L"),
          bind: String(item.bind || ""),
          port: String(item.port === undefined || item.port === null ? "" : item.port),
          targetHost: String(item.targetHost || ""),
          targetPort: String(item.targetPort === undefined || item.targetPort === null ? "" : item.targetPort)
        }
      })
    } else {
      tunnelName = ""
      tunnelHost = ""
      autostart = true
      forwards = [{ type: "L", bind: "127.0.0.1", port: "", targetHost: "", targetPort: "" }]
    }
    if (service) service.loadHosts(false)
  }

  Keys.onEscapePressed: function(event) {
    root.cancelRequested()
    event.accepted = true
  }

  component LabeledField: Column {
    id: field
    property string label: ""
    property string placeholder: ""
    property alias text: input.text
    signal edited(string text)

    spacing: Style.space(2)

    Text {
      textFormat: Text.PlainText
      visible: field.label !== ""
      text: field.label
      color: root.dim
      font.family: root.fontFamily
      font.pixelSize: Style.font.caption
    }
    TextField {
      id: input
      width: parent.width
      foreground: root.foreground
      placeholderText: field.placeholder
      font.family: root.fontFamily
      font.pixelSize: Style.font.body
      onTextChanged: field.edited(input.text)
      Keys.onEscapePressed: function(event) {
        root.cancelRequested()
        event.accepted = true
      }
    }
  }

  Column {
    id: column
    width: parent.width
    spacing: Style.space(12)

    PanelSectionHeader {
      text: root.strings.t(root.editing ? "editor.title.edit" : "editor.title.new")
      foreground: root.foreground
      fontFamily: root.fontFamily
    }

    LabeledField {
      width: parent.width
      label: root.strings.t("editor.name")
      placeholder: root.strings.t("editor.name.placeholder")
      text: root.tunnelName
      onEdited: function(text) {
        root.tunnelName = text
        root.localError = ""
      }
    }

    Column {
      width: parent.width
      spacing: Style.space(2)

      LabeledField {
        id: hostField
        width: parent.width
        label: root.strings.t("editor.host")
        placeholder: root.strings.t("editor.host.placeholder")
        text: root.tunnelHost
        onEdited: function(text) {
          root.tunnelHost = text
          root.localError = ""
        }
      }

      Text {
        textFormat: Text.PlainText
        visible: hostField.activeFocus && root.hostSuggestions.length > 0
        text: root.strings.t("editor.host.suggestions")
        color: root.dim
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
      }

      Column {
        width: parent.width
        spacing: Style.space(2)
        visible: hostField.activeFocus && root.hostSuggestions.length > 0

        Repeater {
          model: root.hostSuggestions
          delegate: CursorSurface {
            required property var modelData
            width: parent.width
            implicitHeight: suggestion.implicitHeight + Style.space(8)
            foreground: root.foreground

            MouseArea {
              anchors.fill: parent
              hoverEnabled: true
              cursorShape: Qt.PointingHandCursor
              onClicked: {
                var alias = String(modelData.alias || "")
                root.tunnelHost = alias
                hostField.text = alias
                root.localError = ""
                hostField.forceActiveFocus()
              }
            }

            Column {
              id: suggestion
              anchors.left: parent.left
              anchors.right: parent.right
              anchors.verticalCenter: parent.verticalCenter
              anchors.leftMargin: Style.space(8)
              anchors.rightMargin: Style.space(8)
              spacing: Style.space(1)

              Text {
                textFormat: Text.PlainText
                width: parent.width
                text: String(modelData.alias || "")
                color: root.foreground
                font.family: root.fontFamily
                font.pixelSize: Style.font.body
                elide: Text.ElideRight
              }
              Text {
                textFormat: Text.PlainText
                visible: text !== ""
                width: parent.width
                text: root.hostDetail(modelData)
                color: root.dim
                font.family: root.fontFamily
                font.pixelSize: Style.font.caption
                elide: Text.ElideRight
              }
            }
          }
        }
      }
    }

    RowLayout {
      width: parent.width
      spacing: Style.space(8)

      Text {
        textFormat: Text.PlainText
        Layout.fillWidth: true
        text: root.strings.t("editor.autostart")
        color: root.foreground
        font.family: root.fontFamily
        font.pixelSize: Style.font.body
      }
      ToggleSwitch {
        checked: root.autostart
        foreground: root.foreground
        onToggled: root.autostart = !root.autostart
      }
    }

    PanelSeparator { foreground: root.foreground }

    PanelSectionHeader {
      text: root.strings.t("editor.forwards")
      foreground: root.foreground
      fontFamily: root.fontFamily
    }

    Repeater {
      model: root.forwards
      delegate: Column {
        id: forwardEditor
        required property var modelData
        required property int index
        width: parent ? parent.width : implicitWidth
        spacing: Style.space(6)

        RowLayout {
          width: parent.width
          spacing: Style.space(6)

          Column {
            Layout.preferredWidth: Style.space(108)
            Layout.alignment: Qt.AlignBottom
            spacing: Style.space(2)

            Text {
              textFormat: Text.PlainText
              text: root.strings.t("editor.forward.type")
              color: root.dim
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
            }
            Dropdown {
              width: parent.width
              showLabel: false
              foreground: root.foreground
              fontFamily: root.fontFamily
              options: [
                { value: "L", label: root.strings.t("editor.forward.typeL") },
                { value: "R", label: root.strings.t("editor.forward.typeR") },
                { value: "D", label: root.strings.t("editor.forward.typeD") }
              ]
              value: String(modelData.type || "L")
              onChanged: function(value) { root.setForwardType(forwardEditor.index, value) }
            }
          }

          LabeledField {
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignBottom
            label: root.strings.t("editor.forward.bind")
            placeholder: root.strings.t("editor.forward.bind.placeholder")
            text: String(modelData.bind || "")
            onEdited: function(text) { root.updateField(forwardEditor.index, "bind", text) }
          }

          LabeledField {
            Layout.preferredWidth: Style.space(72)
            Layout.alignment: Qt.AlignBottom
            label: root.strings.t("editor.forward.port")
            placeholder: root.strings.t("editor.forward.port.placeholder")
            text: String(modelData.port || "")
            onEdited: function(text) { root.updateField(forwardEditor.index, "port", text) }
          }

          PanelActionButton {
            iconText: "󰅖"
            tooltipText: root.strings.t("action.removeForward")
            foreground: root.foreground
            hoverColor: root.urgent
            fontFamily: root.fontFamily
            Layout.alignment: Qt.AlignBottom
            onClicked: root.removeForward(forwardEditor.index)
          }
        }

        RowLayout {
          width: parent.width
          spacing: Style.space(6)
          visible: String(modelData.type || "L") !== "D"

          LabeledField {
            Layout.fillWidth: true
            label: root.strings.t("editor.forward.targetHost")
            placeholder: root.strings.t("editor.forward.targetHost.placeholder")
            text: String(modelData.targetHost || "")
            onEdited: function(text) { root.updateField(forwardEditor.index, "targetHost", text) }
          }

          LabeledField {
            Layout.preferredWidth: Style.space(96)
            label: root.strings.t("editor.forward.targetPort")
            placeholder: root.strings.t("editor.forward.targetPort.placeholder")
            text: String(modelData.targetPort || "")
            onEdited: function(text) { root.updateField(forwardEditor.index, "targetPort", text) }
          }
        }
      }
    }

    Button {
      text: root.strings.t("action.addForward")
      iconText: "󰐕"
      foreground: root.foreground
      fontFamily: root.fontFamily
      bordered: true
      focusable: true
      onClicked: root.addForward()
    }

    Text {
      textFormat: Text.PlainText
      visible: root.displayedError !== ""
      width: parent.width
      text: root.displayedError
      color: root.urgent
      font.family: root.fontFamily
      font.pixelSize: Style.font.bodySmall
      wrapMode: Text.WordWrap
    }

    RowLayout {
      width: parent.width
      spacing: Style.space(8)

      Button {
        text: root.saving ? root.strings.t("editor.saving") : root.strings.t("action.save")
        foreground: root.foreground
        fontFamily: root.fontFamily
        bordered: true
        focusable: true
        enabled: !root.saving
        onClicked: root.submit()
      }

      Button {
        text: root.strings.t("action.cancel")
        foreground: root.foreground
        fontFamily: root.fontFamily
        focusable: true
        enabled: !root.saving
        onClicked: root.cancelRequested()
      }

      Item { Layout.fillWidth: true }

      Button {
        visible: root.editing
        text: root.strings.t("action.delete")
        foreground: root.urgent
        accent: root.urgent
        fontFamily: root.fontFamily
        bordered: true
        focusable: true
        enabled: !root.saving
        onClicked: root.deleteRequested()
      }
    }
  }
}
