import sys
import time
import random
from dataclasses import dataclass
from PyQt6 import QtWidgets, QtCore, QtGui, QtWebEngineWidgets
import pyqtgraph as pg
from OpenGL.GL import *
from OpenGL.GLU import *
from PyQt6.QtOpenGLWidgets import QOpenGLWidget

# =====================================================================
# 1. DISEÑO DE SISTEMA (UI/UX)
# =====================================================================
HORUS_THEME = """
    QMainWindow { background-color: #0A0A0C; }
    QWidget { color: #E0E0E0; font-family: 'Segoe UI', sans-serif; }
    QGroupBox { 
        border: 1px solid #2A2A35; border-radius: 4px; margin-top: 15px; 
        text-transform: uppercase; color: #7A7A8A; font-weight: 800; font-size: 10px;
    }
    QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 5px; }
    QPushButton { 
        background-color: #1A1A1C; border: 1px solid #3A3A45; 
        color: #FFF; padding: 10px; font-weight: bold; border-radius: 4px;
    }
    QPushButton:checked { background-color: #CC0000; border: 1px solid #FF0000; }
    QPushButton:hover:!checked { background-color: #333; }
    QPlainTextEdit { background-color: #050505; border: none; font-family: 'Consolas'; }
"""

# =====================================================================
# 2. MODELO DE DATOS
# =====================================================================
@dataclass
class TelemetryData:
    time: float = 0.0
    alt: float = 0.0
    vel: float = 0.0
    acc: float = 0.0
    pitch: float = 0.0
    roll: float = 0.0
    status: str = "NOMINAL"
    msg: str = "SYSTEMS ONLINE"
    chute_deployed: bool = False

# =====================================================================
# 3. COMPONENTES DE INTERFAZ (WIDGETS REUTILIZABLES)
# =====================================================================

class FlightMetric(QtWidgets.QGroupBox):
    def __init__(self, title, unit):
        super().__init__(title)
        layout = QtWidgets.QVBoxLayout(self)
        self.val = QtWidgets.QLabel("0.0")
        self.val.setStyleSheet("font-size: 32px; color: #FFF; font-weight: bold; font-family: 'Consolas';")
        self.val.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        uni = QtWidgets.QLabel(unit)
        uni.setStyleSheet("color: #00FFCC; font-size: 9px; font-weight: bold; letter-spacing: 1px;")
        uni.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.val); layout.addWidget(uni)

    def update_value(self, value, fmt="{:.1f}"):
        self.val.setText(fmt.format(value))

class MissionLog(QtWidgets.QGroupBox):
    def __init__(self):
        super().__init__("MISSION EVENT LOG")
        layout = QtWidgets.QVBoxLayout(self)
        self.area = QtWidgets.QPlainTextEdit()
        self.area.setReadOnly(True)
        self.area.setStyleSheet("color: #00FF00; font-size: 11px;")
        layout.addWidget(self.area)

    def add_log(self, message, level="INFO"):
        color = {"INFO": "#00FF00", "WARN": "#FFFF00", "CRIT": "#FF0000", "RECO": "#00FFFF"}.get(level, "#FFF")
        t = time.strftime("%H:%M:%S")
        self.area.appendHtml(f'<span style="color:{color}">[{t}] {message}</span>')
        self.area.verticalScrollBar().setValue(self.area.verticalScrollBar().maximum())

# =====================================================================
# 4. VISOR 3D (OPENGL)
# =====================================================================
class Rocket3DView(QOpenGLWidget):
    def __init__(self):
        super().__init__()
        self.alt, self.pitch, self.roll = 0, 0, 0
        self.chute_active = False

    def initializeGL(self):
        glEnable(GL_DEPTH_TEST)
        glEnable(GL_LIGHTING); glEnable(GL_LIGHT0); glEnable(GL_COLOR_MATERIAL)
        glLightfv(GL_LIGHT0, GL_POSITION, [20, 30, 20, 1])
        glClearColor(0.4, 0.6, 0.9, 1.0) # CIELO AZUL

    def paintGL(self):
        glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
        glLoadIdentity()
        y_cam = self.alt / 12.0
        gluPerspective(45, self.width()/self.height(), 0.1, 2000.0)
        gluLookAt(20, y_cam + 10, 25, 0, y_cam + 2, 0, 0, 1, 0)
        
        # Dibujar Pasto
        glDisable(GL_LIGHTING); glColor3f(0.2, 0.4, 0.2)
        glBegin(GL_QUADS)
        for x, z in [(-1000,1000), (1000,1000), (1000,-1000), (-1000,-1000)]: glVertex3f(x,0,z)
        glEnd(); glEnable(GL_LIGHTING)

        # Render Cohete
        glPushMatrix()
        glTranslatef(0, y_cam, 0)
        glRotatef(self.roll, 0, 1, 0)
        glRotatef(self.pitch, 1, 0, 0)
        glRotatef(-90, 1, 0, 0) # Corrección de orientación vertical
        
        q = gluNewQuadric()
        glColor3f(0.9, 0.9, 0.9); gluCylinder(q, 0.3, 0.3, 3.5, 32, 32) # Cuerpo
        glPushMatrix(); glTranslatef(0,0,3.5); glColor3f(0.1,0.1,0.1); gluCylinder(q, 0.3, 0, 1.0, 32, 32); glPopMatrix() # Ojiva
        
        # Aletas
        glColor3f(0.8, 0.1, 0.1)
        for i in range(4):
            glPushMatrix(); glRotatef(i*90,0,0,1)
            glBegin(GL_TRIANGLES); glVertex3f(0.3,0,0); glVertex3f(0.9,0,-0.4); glVertex3f(0.3,0,1.2); glEnd()
            glPopMatrix()
        
        # Paracaídas
        if self.chute_active:
            glPushMatrix(); glTranslatef(0,0,5.0); glColor3f(1.0, 0.5, 0.0); gluSphere(q, 1.5, 16, 16); glPopMatrix()
            
        glPopMatrix()

# =====================================================================
# 5. MOTOR DE TELEMETRÍA (BACKEND)
# =====================================================================
class TelemetryWorker(QtCore.QObject):
    data_received = QtCore.pyqtSignal(TelemetryData)

    def __init__(self):
        super().__init__()
        self._running = True
        self.mode = "Simulation"
        self.reset_flight()

    def reset_flight(self):
        self.t, self.is_failed, self.chute_on, self.apogee = 0.0, False, False, False

    @QtCore.pyqtSlot()
    def process(self):
        while self._running:
            if self.mode == "Simulation":
                self.t += 0.05
                if not self.chute_on:
                    alt = max(0, 250 * self.t - 4.9 * (self.t**2))
                    vel = 250 - 9.8 * self.t
                else:
                    self.alt_deploy -= 6.0 * 0.05
                    alt, vel = max(0, self.alt_deploy), -6.0

                status, msg = "NOMINAL", "NOMINAL FLIGHT"
                
                # Lógica de Eventos
                if vel < 0 and not self.apogee and not self.is_failed:
                    self.apogee = True
                    if random.random() < 0.15: # 15% Probabilidad de Falla
                        self.is_failed = True
                    else:
                        self.chute_on, self.alt_deploy = True, alt
                        status, msg = "RECOVERY", "APOGEE DETECTED - CHUTE DEPLOYED"

                if self.is_failed:
                    status, msg = "CRITICAL", "FAILURE: BALLISTIC DESCENT"
                    p, r = random.uniform(-180, 180), random.uniform(-180, 180)
                elif self.chute_on:
                    status, msg = "RECOVERY", "DESCENT STABILIZED"
                    p, r = -25, (self.t * 8) % 360
                else:
                    p, r = max(-5, 90 - (self.t * 2.0)), (self.t * 20) % 360

                data = TelemetryData(time=self.t, alt=alt, vel=vel, acc=-9.8, 
                                     pitch=p, roll=r, status=status, msg=msg, chute_deployed=self.chute_on)
                if alt <= 0 and self.t > 4: self.reset_flight()
            else:
                data = TelemetryData(status="OFFLINE", msg="WAITING FOR HARDWARE...")
            
            self.data_received.emit(data)
            time.sleep(0.05)

# =====================================================================
# 6. ORQUESTADOR GCS (VENTANA PRINCIPAL)
# =====================================================================
class HorusGCS(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("HORUS SPACE LABS - GROUND CONTROL STATION v6.5")
        self.resize(1600, 900)
        self.setStyleSheet(HORUS_THEME)
        self.last_status = "NOMINAL"
        self._setup_ui()
        self._setup_backend()

    def _setup_ui(self):
        main_widget = QtWidgets.QWidget()
        self.setCentralWidget(main_widget)
        main_layout = QtWidgets.QHBoxLayout(main_widget)

        # Panel Lateral (Métricas)
        side_panel = QtWidgets.QVBoxLayout()
        self.btn_mode = QtWidgets.QPushButton("MODE: SIMULATION")
        self.btn_mode.setCheckable(True)
        self.btn_mode.clicked.connect(self._change_mode)
        
        self.met_alt = FlightMetric("ALTITUDE", "METERS (AGL)")
        self.met_vel = FlightMetric("VELOCITY", "M / SEC")
        self.met_acc = FlightMetric("ACCELERATION", "G-FORCE")
        self.log_box = MissionLog()
        
        for w in [self.btn_mode, self.met_alt, self.met_vel, self.met_acc, self.log_box]: side_panel.addWidget(w)
        main_layout.addLayout(side_panel, 1)

        # Centro (3D y Mapa)
        center_panel = QtWidgets.QVBoxLayout()
        self.view3d = Rocket3DView()
        self.mapa = QtWebEngineWidgets.QWebEngineView()
        self.mapa.setHtml("<body style='background:#0A0A0C; color:#00FFCC; display:flex; justify-content:center; align-items:center; height:100vh; margin:0; font-family:sans-serif;'><h2>GPS TRACKING SYSTEM</h2></body>")
        center_panel.addWidget(self.view3d, 3)
        center_panel.addWidget(self.mapa, 2)
        main_layout.addLayout(center_panel, 3)

        # Derecha (Gráficas)
        graph_panel = QtWidgets.QVBoxLayout()
        self.plot_widget = pg.PlotWidget(title="ALTITUDE PROFILE")
        self.plot_widget.setBackground("#050505")
        self.curve = self.plot_widget.plot(pen=pg.mkPen("#00FFCC", width=2))
        self.history = []
        graph_panel.addWidget(self.plot_widget)
        main_layout.addLayout(graph_panel, 2)

    def _setup_backend(self):
        self.thread = QtCore.QThread()
        self.worker = TelemetryWorker()
        self.worker.moveToThread(self.thread)
        self.worker.data_received.connect(self._update_all)
        self.thread.started.connect(self.worker.process)
        self.thread.start()

    def _change_mode(self):
        self.worker.mode = "Real" if self.btn_mode.isChecked() else "Simulation"
        self.btn_mode.setText(f"MODE: {self.worker.mode.upper()}")
        self.worker.reset_flight()

    def _update_all(self, data):
        # Actualizar UI
        self.met_alt.update_value(data.alt)
        self.met_vel.update_value(data.vel)
        self.met_acc.update_value(data.acc / 9.8, "{:.2f}")
        
        # Actualizar 3D
        self.view3d.alt, self.view3d.pitch, self.view3d.roll = data.alt, data.pitch, data.roll
        self.view3d.chute_active = data.chute_deployed
        self.view3d.update()

        # Actualizar Gráfica
        self.history.append(data.alt)
        if len(self.history) > 200: self.history.pop(0)
        self.curve.setData(self.history)

        # Gestión de Alertas
        if data.status != self.last_status:
            level = "INFO" if data.status == "NOMINAL" else "RECO" if data.status == "RECOVERY" else "CRIT"
            self.log_box.add_log(data.msg, level)
            
            # Cambios visuales de la ventana
            if data.status == "CRITICAL":
                self.setStyleSheet(HORUS_THEME + "QMainWindow { border: 8px solid #FF0000; }")
            elif data.status == "RECOVERY":
                self.setStyleSheet(HORUS_THEME + "QMainWindow { border: 8px solid #00FFFF; }")
            else:
                self.setStyleSheet(HORUS_THEME)
            
            self.last_status = data.status

if __name__ == "__main__":
    app = QtWidgets.QApplication(sys.argv)
    app.setAttribute(QtCore.Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    gui = HorusGCS()
    gui.show()
    sys.exit(app.exec())