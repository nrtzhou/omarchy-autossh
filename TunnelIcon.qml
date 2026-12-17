import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui

Item {
  id: root

  property real iconSize: Style.font.icon
  property color color: Commons.Color.foreground
  property color badgeColor: Commons.Color.urgent
  property bool crossed: false
  property bool warning: false

  width: iconSize
  height: iconSize
  implicitWidth: iconSize
  implicitHeight: iconSize

  readonly property real nodeSize: Math.max(4, Math.round(iconSize * 0.28))
  readonly property real barHeight: Math.max(2, Math.round(iconSize * 0.13))
  readonly property real nodeY: (iconSize - nodeSize) / 2
  readonly property real barY: (iconSize - barHeight) / 2
  readonly property real barX: nodeSize / 2
  readonly property real barWidth: Math.max(0, iconSize - nodeSize)

  // A point-to-point link: two endpoint nodes joined by a bar. Drawn from
  // primitives so it stays crisp in tiny bar slots and follows the theme.
  Rectangle {
    x: root.barX
    y: root.barY
    width: root.barWidth
    height: root.barHeight
    radius: height / 2
    color: root.color
  }
  Rectangle {
    x: 0
    y: root.nodeY
    width: root.nodeSize
    height: root.nodeSize
    radius: width / 2
    color: root.color
  }
  Rectangle {
    x: root.iconSize - root.nodeSize
    y: root.nodeY
    width: root.nodeSize
    height: root.nodeSize
    radius: width / 2
    color: root.color
  }
  Rectangle {
    visible: root.crossed
    anchors.centerIn: parent
    width: parent.width * 1.22
    height: Math.max(2, Math.round(parent.height * 0.14))
    radius: height / 2
    color: root.color
    rotation: -45
  }

  BorderSurface {
    visible: root.warning
    width: Math.max(7, parent.width * 0.42)
    height: width
    radius: width / 2
    color: root.badgeColor
    anchors.right: parent.right
    anchors.bottom: parent.bottom
    borderSpec: Border.flat(Commons.Color.popups.background, 1)

    Text {
      anchors.centerIn: parent
      textFormat: Text.PlainText
      text: "!"
      color: Commons.Color.background
      font.family: Style.font.family
      font.pixelSize: Math.max(6, parent.height * 0.72)
      font.bold: true
    }
  }
}
