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
  property bool hostPicked: false

  readonly property int fieldHeight: fieldMetrics.implicitHeight
  readonly property int typeColumnWidth: Style.space(112)
  readonly property int portColumnWidth: Style.space(84)
  readonly property bool suggestionsVisible: hostField.fieldFocused && !hostPicked && hostSuggestions.length > 0

  signal saveRequested(var tunnel)
  signal cancelRequested()
  signal deleteRequested()

  readonly property bool editing: initial !== null && initial !== undefined
  readonly property string displayedError: externalError !== "" ? externalError : localError

  readonly property var hostSuggestions: {
    var query = String(tunnelHost || "").trim().toLowerCase()
    var source = service && service.hosts instanceof Array ? service.hosts : []
    var all = []
    for (var i = 0; i < source.length; i++) {
      if (String(source[i].alias || "") !== "") all.push(source[i])
    }
    if (query === "") return all.slice(0, 5)
    var exact = false
    var matches = []
    for (var j = 0; j < all.length; j++) {
      var alias = String(all[j].alias || "")
      var lower = alias.toLowerCase()
      if (lower === query) exact = true
      if (lower.indexOf(query) !== -1) matches.push(all[j])
    }
    return (exact ? all : matches).slice(0, 5)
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

  // Measures the kit's TextField height so dropdowns in this form can match it.
  TextField {
    id: fieldMetrics
    visible: false
    width: 200
    foreground: root.foreground
    font.family: root.fontFamily
    font.pixelSize: Style.font.body
  }

  component LabeledField: Column {
    id: field
    property string label: ""
    property string placeholder: ""
    property alias text: input.text
    readonly property bool fieldFocused: input.activeFocus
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
      implicitHeight: root.fieldHeight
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
          root.hostPicked = false
          root.localError = ""
        }
      }

      Connections {
        target: hostField
        function onFieldFocusedChanged() { if (hostField.fieldFocused) root.hostPicked = false }
      }

      Text {
        textFormat: Text.PlainText
        visible: root.suggestionsVisible
        text: root.strings.t("editor.host.suggestions")
        color: root.dim
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
      }

      BorderSurface {
        visible: root.suggestionsVisible
        width: parent.width
        height: suggestionColumn.implicitHeight + Style.space(8)
        radius: Style.cornerRadius
        color: Qt.rgba(root.foreground.r, root.foreground.g, root.foreground.b, 0.04)
        borderSpec: Border.flat(Qt.rgba(root.foreground.r, root.foreground.g, root.foreground.b, 0.16), 1)

        Column {
          id: suggestionColumn
          anchors.left: parent.left
          anchors.right: parent.right
          anchors.top: parent.top
          anchors.margins: Style.space(4)
          spacing: Style.space(2)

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
                  root.hostPicked = true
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

    RowLayout {
      width: parent.width
      spacing: Style.space(6)

      PanelSectionHeader {
        Layout.fillWidth: true
        text: root.strings.t("editor.forwards")
        foreground: root.foreground
        fontFamily: root.fontFamily
      }

      PanelActionButton {
        iconText: "󰐕"
        tooltipText: root.strings.t("action.addForward")
        foreground: root.foreground
        fontFamily: root.fontFamily
        focusable: true
        onClicked: root.addForward()
      }
    }

    Repeater {
      model: root.forwards
      delegate: BorderSurface {
        id: forwardCard
        required property var modelData
        required property int index
        readonly property string kind: String(modelData.type || "L")
        readonly property int pad: Style.space(10)

        width: parent ? parent.width : implicitWidth
        height: cardColumn.implicitHeight + pad * 2
        radius: Style.cornerRadius
        color: Qt.rgba(root.foreground.r, root.foreground.g, root.foreground.b, 0.04)
        borderSpec: Border.flat(Qt.rgba(root.foreground.r, root.foreground.g, root.foreground.b, 0.16), 1)

        Column {
          id: cardColumn
          anchors.left: parent.left
          anchors.right: parent.right
          anchors.top: parent.top
          anchors.margins: forwardCard.pad
          spacing: Style.space(8)

          RowLayout {
            width: parent.width
            spacing: Style.space(6)

            Text {
              textFormat: Text.PlainText
              Layout.fillWidth: true
              text: root.strings.t("editor.forward.index").arg(String(forwardCard.index + 1))
              color: root.dim
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
            }

            PanelActionButton {
              iconText: "󰅖"
              tooltipText: root.strings.t("action.removeForward")
              foreground: root.foreground
              hoverColor: root.urgent
              fontFamily: root.fontFamily
              focusable: true
              onClicked: root.removeForward(forwardCard.index)
            }
          }

          RowLayout {
            width: parent.width
            spacing: Style.space(6)

            Column {
              Layout.preferredWidth: root.typeColumnWidth
              Layout.alignment: Qt.AlignTop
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
                rowHeight: root.fieldHeight
                foreground: root.foreground
                fontFamily: root.fontFamily
                options: [
                  { value: "L", label: root.strings.t("editor.forward.typeL") },
                  { value: "R", label: root.strings.t("editor.forward.typeR") },
                  { value: "D", label: root.strings.t("editor.forward.typeD") }
                ]
                value: String(modelData.type || "L")
                onChanged: function(value) { root.setForwardType(forwardCard.index, value) }
              }
            }

            LabeledField {
              Layout.fillWidth: true
              Layout.alignment: Qt.AlignTop
              label: root.strings.t("editor.forward.bind")
              placeholder: root.strings.t("editor.forward.bind.placeholder")
              text: String(modelData.bind || "")
              onEdited: function(text) { root.updateField(forwardCard.index, "bind", text) }
            }

            LabeledField {
              Layout.preferredWidth: root.portColumnWidth
              Layout.alignment: Qt.AlignTop
              label: root.strings.t("editor.forward.port")
              placeholder: root.strings.t("editor.forward.port.placeholder")
              text: String(modelData.port || "")
              onEdited: function(text) { root.updateField(forwardCard.index, "port", text) }
            }
          }

          RowLayout {
            width: parent.width
            spacing: Style.space(6)
            visible: forwardCard.kind !== "D"

            LabeledField {
              Layout.fillWidth: true
              Layout.alignment: Qt.AlignTop
              label: root.strings.t("editor.forward.targetHost")
              placeholder: root.strings.t("editor.forward.targetHost.placeholder")
              text: String(modelData.targetHost || "")
              onEdited: function(text) { root.updateField(forwardCard.index, "targetHost", text) }
            }

            LabeledField {
              Layout.preferredWidth: root.portColumnWidth
              Layout.alignment: Qt.AlignTop
              label: root.strings.t("editor.forward.targetPort")
              placeholder: root.strings.t("editor.forward.targetPort.placeholder")
              text: String(modelData.targetPort || "")
              onEdited: function(text) { root.updateField(forwardCard.index, "targetPort", text) }
            }
          }
        }
      }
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
