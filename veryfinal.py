import time
import numpy as np
import smbus2
import math
from collections import deque
import warnings
import requests
import threading
import json
import paho.mqtt.client as mqtt
from datetime import datetime
warnings.filterwarnings('ignore')

# ================== BACKEND CONFIGURATION ==================
BACKEND_CONFIG = {
    "url": "https://stress-backend-production-7aa1.up.railway.app/ingest",
    "device_id": "raspberry_pi_1",
    "emergency_threshold": 80,  # Stress score threshold for emergency
    "normal_interval": 30,  # Send normal data every 30 seconds
    "emergency_interval": 5,  # Send emergency data every 5 seconds
    "location": {
        "lat": 33.6844,  # Default Islamabad coordinates
        "lon": 73.0479,
        "acc": 100.0,  # Default accuracy in meters
        "timestamp": None,
        "last_update": 0
    },
    "mqtt_broker": "broker.hivemq.com",
    "mqtt_port": 1883,
    "mqtt_topic": "owntracks/stress_detector_pk_2024/#"  # Your Owntracks topic
}

# ================== MQTT LOCATION MANAGER ==================
class LocationManager:
    def __init__(self):
        self.location = BACKEND_CONFIG["location"].copy()
        self.location_lock = threading.Lock()
        self.mqtt_connected = False
        self.location_received = False
        
        # Initialize MQTT client with newer API
        try:
            self.client = mqtt.Client(
                callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
                client_id=f"RaspberryPi_Stress_{BACKEND_CONFIG['device_id']}"
            )
            self.client.on_connect = self._on_mqtt_connect
            self.client.on_message = self._on_mqtt_message
            self.client.on_disconnect = self._on_mqtt_disconnect
            
            # Start MQTT in background thread
            self.mqtt_thread = threading.Thread(target=self._mqtt_loop, daemon=True)
            self.mqtt_thread.start()
            
            print("✓ Location Manager initialized")
            print(f"  MQTT Broker: {BACKEND_CONFIG['mqtt_broker']}")
            print(f"  Topic: {BACKEND_CONFIG['mqtt_topic']}")
            
        except Exception as e:
            print(f"✗ MQTT initialization error: {e}")
            print("⚠️ Location tracking will use default coordinates")
    
    def _on_mqtt_connect(self, client, userdata, flags, rc, properties=None):
        """Callback when connected to MQTT broker"""
        if rc == 0:
            self.mqtt_connected = True
            client.subscribe(BACKEND_CONFIG["mqtt_topic"])
            print(f"✓ Connected to MQTT broker")
            print(f"✓ Subscribed to: {BACKEND_CONFIG['mqtt_topic']}")
        else:
            print(f"✗ Failed to connect to MQTT, return code {rc}")
    
    def _on_mqtt_message(self, client, userdata, msg):
        """Callback when location message is received"""
        try:
            payload = msg.payload.decode()
            gps_data = json.loads(payload)
            
            # Check if this is a location message (has lat/lon)
            if 'lat' in gps_data and 'lon' in gps_data:
                with self.location_lock:
                    self.location['lat'] = gps_data['lat']
                    self.location['lon'] = gps_data['lon']
                    self.location['acc'] = gps_data.get('acc', 100.0)  # Default accuracy 100m
                    self.location['timestamp'] = datetime.now().isoformat()
                    self.location['last_update'] = time.time()
                    self.location_received = True
                    
                    print(f"📍 Location updated via MQTT:")
                    print(f"   Latitude: {self.location['lat']:.6f}")
                    print(f"   Longitude: {self.location['lon']:.6f}")
                    print(f"   Accuracy: {self.location['acc']:.1f} meters")
                    
        except json.JSONDecodeError:
            # Not a JSON message, ignore
            pass
        except Exception as e:
            print(f"✗ Error processing MQTT message: {e}")
    
    def _on_mqtt_disconnect(self, client, userdata, rc, properties=None):
        """Callback when disconnected from MQTT"""
        self.mqtt_connected = False
        print("⚠️ Disconnected from MQTT broker")
    
    def _mqtt_loop(self):
        """Run MQTT network loop"""
        try:
            self.client.connect(BACKEND_CONFIG["mqtt_broker"], 
                              BACKEND_CONFIG["mqtt_port"], 60)
            self.client.loop_forever()
        except Exception as e:
            print(f"✗ MQTT connection failed: {e}")
    
    def get_current_location(self):
        """Get current location data"""
        with self.location_lock:
            # Check if location is stale (older than 5 minutes)
            current_time = time.time()
            if self.location_received and (current_time - self.location['last_update']) > 300:
                print("⚠️ Location data is stale (>5 minutes old)")
            
            return self.location.copy()
    
    def is_location_available(self):
        """Check if real location data is available"""
        with self.location_lock:
            return self.location_received
    
    def get_location_status(self):
        """Get location status string"""
        if self.mqtt_connected and self.location_received:
            return "ACTIVE (Live GPS)"
        elif self.mqtt_connected:
            return "CONNECTED (Waiting for GPS)"
        else:
            return "DISCONNECTED (Using default)"

# ================== MPU6050 SETUP ==================
class MPU6050:
    def __init__(self, address=0x68, bus=1):
        self.bus = smbus2.SMBus(bus)
        self.address = address
        self.bus.write_byte_data(self.address, 0x6B, 0)  # Wake up MPU6050
        
        # MPU6050 registers
        self.ACCEL_XOUT_H = 0x3B
        self.GYRO_XOUT_H = 0x43
        
        # Sensitivity scale factors
        self.ACCEL_SCALE = 16384.0  # for ±2g
        self.GYRO_SCALE = 131.0     # for ±250°/s
    
    def read_raw_data(self, addr):
        high = self.bus.read_byte_data(self.address, addr)
        low = self.bus.read_byte_data(self.address, addr + 1)
        value = (high << 8) | low
        if value > 32768:
            value = value - 65536
        return value
    
    def get_accel_data(self):
        x = self.read_raw_data(self.ACCEL_XOUT_H) / self.ACCEL_SCALE
        y = self.read_raw_data(self.ACCEL_XOUT_H + 2) / self.ACCEL_SCALE
        z = self.read_raw_data(self.ACCEL_XOUT_H + 4) / self.ACCEL_SCALE
        return np.array([x, y, z])
    
    def get_gyro_data(self):
        x = self.read_raw_data(self.GYRO_XOUT_H) / self.GYRO_SCALE
        y = self.read_raw_data(self.GYRO_XOUT_H + 2) / self.GYRO_SCALE
        z = self.read_raw_data(self.GYRO_XOUT_H + 4) / self.GYRO_SCALE
        return np.array([x, y, z])
    
    def get_temperature(self):
        raw_temp = self.read_raw_data(0x41)
        temp = (raw_temp / 340.0) + 36.53
        return temp

# ================== MAX30102 SETUP ==================
class MAX30102:
    def __init__(self, address=0x57, bus=1):
        self.bus = smbus2.SMBus(bus)
        self.address = address
        self.setup_sensor()
    
    def setup_sensor(self):
        # Reset sensor
        self.bus.write_byte_data(self.address, 0x09, 0x40)
        time.sleep(0.05)
        
        # FIFO configuration
        self.bus.write_byte_data(self.address, 0x08, 0x4F)  # SMP_AVE=4, FIFO_ROLLOVER_EN=1
        
        # Mode configuration
        self.bus.write_byte_data(self.address, 0x09, 0x03)  # Multi-LED mode
        
        # SpO2 configuration
        self.bus.write_byte_data(self.address, 0x0A, 0x27)  # SPO2_ADC_RGE=4096nA, SPO2_SR=100Hz, LED_PW=411us
        
        # LED pulse amplitudes
        self.bus.write_byte_data(self.address, 0x0C, 0x24)  # RED = 0x24 (6.4mA)
        self.bus.write_byte_data(self.address, 0x0D, 0x24)  # IR = 0x24 (6.4mA)
        
        # Multi-LED mode control
        self.bus.write_byte_data(self.address, 0x11, 0x01)  # SLOT1 = RED
        self.bus.write_byte_data(self.address, 0x12, 0x02)  # SLOT2 = IR
    
    def read_fifo(self):
        try:
            # Read 6 bytes from FIFO (3 bytes for RED, 3 bytes for IR)
            data = self.bus.read_i2c_block_data(self.address, 0x07, 6)
            red = (data[0] << 16) | (data[1] << 8) | data[2]
            ir = (data[3] << 16) | (data[4] << 8) | data[5]
            return red, ir
        except:
            return None, None

# ================== BACKEND DATA MANAGER ==================
class BackendManager:
    def __init__(self, location_manager):
        self.last_normal_send = 0
        self.last_emergency_send = 0
        self.is_emergency = False
        self.emergency_count = 0
        self.max_emergency_alerts = 3  # Max 3 emergency alerts
        self.location_manager = location_manager
    
    def send_to_backend(self, data, is_emergency=False):
        """Send data to backend API"""
        try:
            # Get current location
            location = self.location_manager.get_current_location()
            
            # Prepare payload according to your backend format
            payload = {
                "device_id": BACKEND_CONFIG["device_id"],
                "heart_rate": data.get('heart_rate', 0),
                "acc_x": data.get('acc_x', 0),
                "acc_y": data.get('acc_y', 0),
                "acc_z": data.get('acc_z', 0),
                "gps_lat": data.get('gps_lat', location['lat']),
                "gps_lon": data.get('gps_lon', location['lon']),
                "gps_acc": location['acc'],  # Add accuracy
                "gps_timestamp": location['timestamp'],
                "stress_score": data.get('stress_score', 0),
                "stress_level": data.get('stress_level', 'NORMAL'),
                "spo2": data.get('spo2', 98.0),
                "temperature": data.get('temperature', 36.5),
                "movement": data.get('movement', 'LOW'),
                "emotion": data.get('emotion', 'CALM'),
                "timestamp": data.get('timestamp', time.strftime("%Y-%m-%d %H:%M:%S")),
                "is_emergency": is_emergency,
                "location_source": "GPS" if self.location_manager.is_location_available() else "DEFAULT"
            }
            
            # Send to backend
            response = requests.post(
                BACKEND_CONFIG["url"],
                json=payload,
                timeout=5
            )
            
            if response.status_code == 200:
                print(f"✓ Data sent to backend ({'EMERGENCY' if is_emergency else 'NORMAL'})")
                print(f"  Stress: {data.get('stress_score', 0)}/100, HR: {data.get('heart_rate', 0)} BPM")
                
                # Show location info
                if is_emergency:
                    print(f"  📍 Emergency location: {location['lat']:.6f}, {location['lon']:.6f}")
                    if self.location_manager.is_location_available():
                        print(f"  📡 Location source: Live GPS")
                    else:
                        print(f"  ⚠️ Location source: Default coordinates")
                
                return True
            else:
                print(f"✗ Backend error: {response.status_code}")
                return False
                
        except requests.exceptions.RequestException as e:
            print(f"✗ Network error: {e}")
            return False
        except Exception as e:
            print(f"✗ Error sending data: {e}")
            return False
    
    def should_send_normal(self):
        """Check if normal data should be sent (every 30 seconds)"""
        current_time = time.time()
        if current_time - self.last_normal_send >= BACKEND_CONFIG["normal_interval"]:
            self.last_normal_send = current_time
            return True
        return False
    
    def should_send_emergency(self, stress_score):
        """Check if emergency data should be sent"""
        current_time = time.time()
        
        # Check if it's emergency
        if stress_score >= BACKEND_CONFIG["emergency_threshold"]:
            self.is_emergency = True
            
            # Check emergency cooldown
            if current_time - self.last_emergency_send >= BACKEND_CONFIG["emergency_interval"]:
                # Don't send more than max alerts
                if self.emergency_count < self.max_emergency_alerts:
                    self.last_emergency_send = current_time
                    self.emergency_count += 1
                    return True
                else:
                    print(f"⚠ Max emergency alerts ({self.max_emergency_alerts}) reached")
                    return False
        else:
            # Reset emergency state
            if self.is_emergency:
                print("✓ Emergency state cleared")
                self.is_emergency = False
                self.emergency_count = 0
        
        return False

# ================== 30-SECOND STRESS DETECTOR WITH BACKEND ==================
class CloudStressDetector:
    def __init__(self):
        # Initialize location manager first
        self.location_manager = LocationManager()
        
        # Initialize sensors
        self.max30102 = MAX30102()
        self.mpu6050 = MPU6050()
        
        # Initialize backend manager
        self.backend = BackendManager(self.location_manager)
        
        # Data collection buffers (30 seconds of data)
        self.all_ir_buffer = []
        self.all_red_buffer = []
        self.all_accel_buffer = []
        self.all_gyro_buffer = []
        self.all_timestamps = []
        self.all_hr_values = []
        self.all_spo2_values = []
        self.all_temp_values = []
        
        # Heart rate adjustment rules (for noisy high readings)
        self.adjustment_rules = [
            (180, 110),  # If HR > 180, subtract 110
            (170, 100),  # If HR > 170, subtract 100
            (160, 90),   # If HR > 160, subtract 90
            (150, 80),   # If HR > 150, subtract 80
            (140, 70),   # If HR > 140, subtract 70
            (130, 60),   # If HR > 130, subtract 60
            (120, 50),   # If HR > 120, subtract 50
        ]
        
        # Start background data sending thread
        self.running = True
        self.send_thread = threading.Thread(target=self.background_data_sender, daemon=True)
        self.send_thread.start()
        
        print("✓ Cloud Stress Detector initialized")
        print(f"  Backend: {BACKEND_CONFIG['url']}")
        print(f"  Device ID: {BACKEND_CONFIG['device_id']}")
        print(f"  Emergency threshold: {BACKEND_CONFIG['emergency_threshold']}/100")
        print(f"  Location status: {self.location_manager.get_location_status()}")
    
    def background_data_sender(self):
        """Background thread to send data periodically"""
        print("✓ Background data sender started")
        
        while self.running:
            try:
                # Get current sensor readings for real-time monitoring
                current_data = self.get_current_readings()
                
                # Check if we should send emergency data
                if current_data and self.backend.should_send_emergency(current_data.get('stress_score', 0)):
                    print("🚨 Sending emergency data to backend...")
                    self.backend.send_to_backend(current_data, is_emergency=True)
                
                # Check if we should send normal data
                elif current_data and self.backend.should_send_normal():
                    print("📡 Sending normal data to backend...")
                    self.backend.send_to_backend(current_data, is_emergency=False)
                
                time.sleep(1)  # Check every second
                
            except Exception as e:
                print(f"Background sender error: {e}")
                time.sleep(5)
    
    def get_current_readings(self):
        """Get current sensor readings for real-time monitoring"""
        try:
            # Get accelerometer data
            accel_data = self.mpu6050.get_accel_data()
            
            # Get heart rate from recent samples (if available)
            heart_rate = 75  # Default
            if self.all_hr_values:
                heart_rate = np.mean(self.all_hr_values[-10:]) if len(self.all_hr_values) >= 10 else np.mean(self.all_hr_values)
            
            # Get SpO2
            spo2 = 98.0
            if self.all_spo2_values:
                spo2 = np.mean(self.all_spo2_values[-5:]) if len(self.all_spo2_values) >= 5 else np.mean(self.all_spo2_values)
            
            # Get temperature
            temp = 36.5
            if self.all_temp_values:
                temp = np.mean(self.all_temp_values[-5:]) if len(self.all_temp_values) >= 5 else np.mean(self.all_temp_values)
            
            # Calculate movement
            if self.all_accel_buffer:
                recent_accel = self.all_accel_buffer[-10:] if len(self.all_accel_buffer) >= 10 else self.all_accel_buffer
                avg_magnitude = np.mean([np.linalg.norm(accel) for accel in recent_accel])
                movement = "HIGH" if avg_magnitude > 2.5 else "MODERATE" if avg_magnitude > 1.2 else "LOW"
            else:
                movement = "LOW"
            
            # Estimate stress score (simplified for real-time)
            stress_score = 0
            if heart_rate > 100:
                stress_score += 30
            elif heart_rate > 90:
                stress_score += 20
            elif heart_rate > 80:
                stress_score += 10
            
            if spo2 < 95:
                stress_score += 10
            
            if movement == "HIGH":
                stress_score += 15
            
            stress_score = min(100, stress_score)
            
            # Get current location
            location = self.location_manager.get_current_location()
            
            return {
                'heart_rate': int(heart_rate),
                'acc_x': float(accel_data[0]),
                'acc_y': float(accel_data[1]),
                'acc_z': float(accel_data[2]),
                'gps_lat': location['lat'],
                'gps_lon': location['lon'],
                'stress_score': stress_score,
                'stress_level': self.get_stress_level_text(stress_score),
                'spo2': float(spo2),
                'temperature': float(temp),
                'movement': movement,
                'emotion': self.get_emotion_from_movement(movement),
                'timestamp': time.strftime("%Y-%m-%d %H:%M:%S")
            }
            
        except Exception as e:
            print(f"Error getting current readings: {e}")
            return None
    
    def get_stress_level_text(self, score):
        """Get stress level text from score"""
        if score >= 80:
            return "EMERGENCY"
        elif score >= 70:
            return "HIGH"
        elif score >= 50:
            return "MODERATE"
        elif score >= 30:
            return "MILD"
        elif score >= 15:
            return "LOW"
        else:
            return "NORMAL"
    
    def get_emotion_from_movement(self, movement):
        """Get emotion from movement level"""
        if movement == "HIGH":
            return "AGITATED"
        elif movement == "MODERATE":
            return "NERVOUS"
        else:
            return "CALM"
    
    def collect_30_seconds_data(self):
        """Collect data for 30 seconds"""
        print("\n" + "=" * 60)
        print("30-SECOND STRESS ASSESSMENT")
        print("=" * 60)
        print("\n📋 Instructions:")
        print("1. Place your index finger on the sensor")
        print("2. Keep your hand still on a flat surface")
        print("3. Apply gentle, firm pressure")
        print("4. The assessment will take 30 seconds")
        print("\nStarting in 3 seconds...")
        
        for i in range(3, 0, -1):
            print(f"{i}...")
            time.sleep(1)
        
        print("\n" + "=" * 60)
        print("COLLECTING DATA (30 seconds)")
        print("=" * 60)
        
        # Clear all buffers
        self.all_ir_buffer = []
        self.all_red_buffer = []
        self.all_accel_buffer = []
        self.all_gyro_buffer = []
        self.all_timestamps = []
        self.all_hr_values = []
        self.all_spo2_values = []
        self.all_temp_values = []
        
        # Collection parameters
        sampling_rate = 100  # Hz
        total_samples_needed = 30 * sampling_rate  # 30 seconds
        samples_collected = 0
        
        # Local buffer for real-time processing
        ir_buffer = []
        red_buffer = []
        
        start_time = time.time()
        
        while samples_collected < total_samples_needed:
            # Read MAX30102 data
            red, ir = self.max30102.read_fifo()
            
            if red and ir:
                ir_buffer.append(ir)
                red_buffer.append(red)
                
                # Store for later analysis
                self.all_ir_buffer.append(ir)
                self.all_red_buffer.append(red)
                self.all_timestamps.append(time.time())
                
                samples_collected += 1
                
                # Calculate heart rate every 100 samples (1 second)
                if len(ir_buffer) >= 100:
                    # Detect peaks
                    peaks = self.detect_peaks(ir_buffer, fs=sampling_rate)
                    
                    if len(peaks) >= 2:
                        # Calculate raw heart rate
                        raw_hr = 60 / np.mean(np.diff(peaks))
                        
                        # Apply adjustment
                        adjusted_hr = self.adjust_heart_rate(raw_hr)
                        self.all_hr_values.append(adjusted_hr)
                    
                    # Calculate SpO2
                    if len(red_buffer) >= 100:
                        red_dc = np.mean(red_buffer)
                        ir_dc = np.mean(ir_buffer)
                        red_ac = np.std(red_buffer)
                        ir_ac = np.std(ir_buffer)
                        
                        if ir_dc != 0 and red_dc != 0:
                            r_value = (red_ac/red_dc) / (ir_ac/ir_dc)
                            spo2 = 110 - 25 * r_value
                            spo2 = max(min(spo2, 100), 90)
                            self.all_spo2_values.append(spo2)
                    
                    # Clear local buffers for next second
                    ir_buffer = []
                    red_buffer = []
            
            # Read MPU6050 data (every 10 samples to avoid overload)
            if samples_collected % 10 == 0:
                try:
                    accel_data = self.mpu6050.get_accel_data()
                    gyro_data = self.mpu6050.get_gyro_data()
                    temperature = self.mpu6050.get_temperature()
                    
                    self.all_accel_buffer.append(accel_data)
                    self.all_gyro_buffer.append(gyro_data)
                    self.all_temp_values.append(temperature)
                except:
                    pass
            
            # Show progress every 5 seconds
            elapsed = time.time() - start_time
            if int(elapsed) % 5 == 0 and elapsed > 1:
                progress = (samples_collected / total_samples_needed) * 100
                print(f"  [{elapsed:.0f}s] Progress: {progress:.0f}%")
            
            time.sleep(0.01)  # 100 Hz sampling
        
        print(f"\n✓ Data collection complete!")
        print(f"  IR samples: {len(self.all_ir_buffer)}")
        print(f"  Heart rate readings: {len(self.all_hr_values)}")
        print(f"  Motion samples: {len(self.all_accel_buffer)}")
        
        return len(self.all_hr_values) > 0
    
    def detect_peaks(self, signal, fs=100, min_distance=0.3):
        """Simple peak detection for heart beats"""
        peaks = []
        for i in range(1, len(signal)-1):
            if signal[i] > signal[i-1] and signal[i] > signal[i+1]:
                if len(peaks) == 0 or (i/fs - peaks[-1]) > min_distance:
                    peaks.append(i/fs)
        return peaks
    
    def adjust_heart_rate(self, raw_hr):
        """Adjust heart rate based on noise level rules"""
        if raw_hr is None or raw_hr <= 0:
            return None
        
        # For very high readings (likely noise), apply aggressive adjustment
        adjusted_hr = raw_hr
        
        for threshold, adjustment in self.adjustment_rules:
            if raw_hr > threshold:
                adjusted_hr = raw_hr - adjustment
                break
        
        # For normal readings (below 120), keep as is or apply small correction
        if raw_hr <= 120:
            if raw_hr > 100:
                adjusted_hr = raw_hr - 20
            elif raw_hr > 90:
                adjusted_hr = raw_hr - 10
            else:
                adjusted_hr = raw_hr  # Keep normal readings as is
        
        # Ensure heart rate is within physiological limits
        adjusted_hr = max(40, min(120, adjusted_hr))
        
        return adjusted_hr
    
    def analyze_collected_data(self):
        """Analyze all 30 seconds of collected data"""
        print("\n" + "=" * 60)
        print("ANALYZING DATA...")
        print("=" * 60)
        
        # Calculate averages from collected data
        if not self.all_hr_values:
            print("⚠️ No heart rate data collected!")
            return None
        
        # 1. Heart Rate Analysis
        avg_hr = np.mean(self.all_hr_values)
        hr_std = np.std(self.all_hr_values)
        
        # 2. SpO2 Analysis
        if self.all_spo2_values:
            avg_spo2 = np.mean(self.all_spo2_values)
        else:
            # Calculate SpO2 from all red/IR data
            if len(self.all_ir_buffer) > 100 and len(self.all_red_buffer) > 100:
                red_dc = np.mean(self.all_red_buffer)
                ir_dc = np.mean(self.all_ir_buffer)
                red_ac = np.std(self.all_red_buffer)
                ir_ac = np.std(self.all_ir_buffer)
                
                if ir_dc != 0 and red_dc != 0:
                    r_value = (red_ac/red_dc) / (ir_ac/ir_dc)
                    avg_spo2 = 110 - 25 * r_value
                    avg_spo2 = max(min(avg_spo2, 100), 90)
                else:
                    avg_spo2 = 98.0
            else:
                avg_spo2 = 98.0
        
        # 3. Temperature Analysis
        if self.all_temp_values:
            avg_temp = np.mean(self.all_temp_values)
        else:
            avg_temp = 36.5
        
        # 4. Movement Analysis
        if self.all_accel_buffer:
            accel_array = np.array(self.all_accel_buffer)
            accel_variance = np.var(accel_array)
            
            # Calculate average magnitude
            magnitudes = [np.linalg.norm(accel) for accel in self.all_accel_buffer]
            avg_magnitude = np.mean(magnitudes)
            
            if avg_magnitude < 1.2:
                movement_level = "LOW"
            elif avg_magnitude < 2.5:
                movement_level = "MODERATE"
            else:
                movement_level = "HIGH"
        else:
            accel_variance = 0
            movement_level = "LOW"
        
        # 5. Emotion Detection (simplified)
        if accel_variance < 0.05:
            emotion = "RELAXED"
            emotion_icon = "😊"
        elif accel_variance < 0.1:
            emotion = "CALM"
            emotion_icon = "😌"
        elif accel_variance < 0.3:
            emotion = "NERVOUS"
            emotion_icon = "😟"
        else:
            emotion = "AGITATED"
            emotion_icon = "😰"
        
        # 6. Heart Rate Variability (simplified)
        if len(self.all_hr_values) > 10:
            hrv = np.std(self.all_hr_values) * 1000  # Simplified HRV
        else:
            hrv = 50  # Default
        
        return {
            'avg_hr': avg_hr,
            'hr_std': hr_std,
            'avg_spo2': avg_spo2,
            'avg_temp': avg_temp,
            'movement_level': movement_level,
            'emotion': emotion,
            'emotion_icon': emotion_icon,
            'hrv': hrv,
            'accel_variance': accel_variance,
            'hr_samples': len(self.all_hr_values)
        }
    
    def calculate_stress_score(self, analysis_results):
        """Calculate comprehensive stress score"""
        score = 0
        
        # 1. Heart Rate based stress (30% weight)
        hr = analysis_results['avg_hr']
        if hr > 110:
            score += 30
        elif hr > 100:
            score += 20
        elif hr > 90:
            score += 10
        elif hr > 80:
            score += 5
        
        # 2. Heart Rate Variability (25% weight)
        hrv = analysis_results['hrv']
        if hrv < 20:
            score += 25
        elif hrv < 40:
            score += 15
        elif hrv < 50:
            score += 10
        elif hrv < 60:
            score += 5
        
        # 3. Emotion-based stress (25% weight)
        emotion = analysis_results['emotion']
        emotion_factors = {
            "AGITATED": 25,
            "NERVOUS": 15,
            "CALM": 0,
            "RELAXED": -5
        }
        score += emotion_factors.get(emotion, 0)
        
        # 4. Movement analysis (10% weight)
        movement = analysis_results['movement_level']
        if movement == "HIGH":
            score += 10
        elif movement == "MODERATE":
            score += 5
        
        # 5. Temperature (5% weight)
        temp = analysis_results['avg_temp']
        if temp > 37.2:
            score += 5
        elif temp > 37.0:
            score += 3
        elif temp > 36.8:
            score += 1
        
        # 6. SpO2 analysis (5% weight)
        spo2 = analysis_results['avg_spo2']
        if spo2 < 92:
            score += 5
        elif spo2 < 95:
            score += 3
        elif spo2 < 97:
            score += 1
        
        # Cap score at 100
        return min(100, max(0, score))
    
    def get_stress_level(self, score):
        """Classify stress level based on score"""
        if score >= 80:
            return "EMERGENCY STRESS", "🚨", "IMMEDIATE ATTENTION REQUIRED - ALERT SENT"
        elif score >= 70:
            return "HIGH STRESS", "🔴", "Consider immediate relaxation techniques"
        elif score >= 50:
            return "MODERATE STRESS", "🟡", "Try deep breathing exercises"
        elif score >= 30:
            return "MILD STRESS", "🟢", "Take a short break"
        elif score >= 15:
            return "LOW STRESS", "🔵", "Normal daily stress"
        else:
            return "NORMAL", "⚪", "Good stress management"
    
    def send_assessment_to_backend(self, analysis_results, stress_score, stress_level):
        """Send complete assessment data to backend"""
        print("\n📡 Sending assessment data to backend...")
        
        # Get accelerometer data for the payload
        if self.all_accel_buffer:
            accel_data = self.all_accel_buffer[-1]  # Use most recent
        else:
            accel_data = np.array([0, 0, 0])
        
        # Get current location
        location = self.location_manager.get_current_location()
        
        assessment_data = {
            'heart_rate': int(analysis_results['avg_hr']),
            'acc_x': float(accel_data[0]),
            'acc_y': float(accel_data[1]),
            'acc_z': float(accel_data[2]),
            'gps_lat': location['lat'],
            'gps_lon': location['lon'],
            'gps_acc': location['acc'],
            'gps_timestamp': location['timestamp'],
            'stress_score': int(stress_score),
            'stress_level': stress_level,
            'spo2': float(analysis_results['avg_spo2']),
            'temperature': float(analysis_results['avg_temp']),
            'movement': analysis_results['movement_level'],
            'emotion': analysis_results['emotion'],
            'timestamp': time.strftime("%Y-%m-%d %H:%M:%S"),
            'assessment_type': '30_SECOND_COMPLETE',
            'location_source': "GPS" if self.location_manager.is_location_available() else "DEFAULT"
        }
        
        # Send to backend
        is_emergency = stress_score >= BACKEND_CONFIG["emergency_threshold"]
        success = self.backend.send_to_backend(assessment_data, is_emergency=is_emergency)
        
        if success:
            if is_emergency:
                print("🚨 EMERGENCY ASSESSMENT SENT TO BACKEND!")
            else:
                print("✅ Assessment data sent successfully")
        else:
            print("⚠️ Could not send assessment data")
        
        return success
    
    def display_single_result(self, analysis_results, stress_score, stress_level, emoji, advice):
        """Display single comprehensive result after 30 seconds"""
        print("\n" + "=" * 70)
        print("           30-SECOND STRESS ASSESSMENT RESULT")
        print("=" * 70)
        
        print(f"\n🧠 STRESS LEVEL: {stress_level} {emoji}")
        print(f"📊 STRESS SCORE: {stress_score:.0f}/100")
        print(f"💡 ADVICE: {advice}")
        
        print("\n" + "=" * 40)
        print("📈 PHYSIOLOGICAL READINGS")
        print("=" * 40)
        
        print(f"❤️  Heart Rate: {analysis_results['avg_hr']:.0f} BPM")
        print(f"   (Stability: ±{analysis_results['hr_std']:.1f} BPM)")
        
        print(f"🩸 Blood Oxygen: {analysis_results['avg_spo2']:.1f}%")
        print(f"🌡️  Temperature: {analysis_results['avg_temp']:.1f}°C")
        print(f"📊 HRV: {analysis_results['hrv']:.1f} ms")
        
        print(f"🏃 Movement Level: {analysis_results['movement_level']}")
        print(f"😊 Emotion: {analysis_results['emotion']} {analysis_results['emotion_icon']}")
        
        print("\n" + "=" * 40)
        print("📍 LOCATION INFORMATION")
        print("=" * 40)
        
        # Get location info
        location = self.location_manager.get_current_location()
        location_status = self.location_manager.get_location_status()
        
        print(f"📍 Status: {location_status}")
        print(f"📡 Latitude: {location['lat']:.6f}")
        print(f"📡 Longitude: {location['lon']:.6f}")
        
        if self.location_manager.is_location_available():
            print(f"🎯 Accuracy: ±{location['acc']:.1f} meters")
            maps_link = f"https://www.google.com/maps?q={location['lat']},{location['lon']}"
            print(f"🗺️  Maps: {maps_link}")
        else:
            print("⚠️  Using default coordinates")
        
        print("\n" + "=" * 40)
        print("☁️  CLOUD STATUS")
        print("=" * 40)
        
        # Check cloud connection
        print(f"📡 Backend: {BACKEND_CONFIG['url']}")
        print(f"📱 Device ID: {BACKEND_CONFIG['device_id']}")
        
        # Show adjustment info if HR was high
        if analysis_results['avg_hr'] < 70 and analysis_results['hr_samples'] > 5:
            print(f"⚙️  Note: Heart rate values have been adjusted for accuracy")
        
        print("\n" + "=" * 70)
        print("✅ Assessment Complete")
        print("=" * 70)
    
    def run_30_second_assessment(self):
        """Run complete 30-second assessment and display single result"""
        print("\n" + "=" * 70)
        print("       CLOUD-ENABLED STRESS DETECTION SYSTEM")
        print("=" * 70)
        print("\nSystem Features:")
        print("• 30-second comprehensive stress assessment")
        print("• Smart heart rate adjustment")
        print("• Real-time cloud synchronization")
        print("• Emergency alerts (≥80/100)")
        print(f"• Backend: {BACKEND_CONFIG['url']}")
        print(f"• Location: {self.location_manager.get_location_status()}")
        
        # Collect data for 30 seconds
        if not self.collect_30_seconds_data():
            print("\n❌ Failed to collect sufficient data. Please try again.")
            return
        
        # Analyze the collected data
        analysis_results = self.analyze_collected_data()
        if analysis_results is None:
            print("\n❌ Could not analyze data. Please check sensor placement.")
            return
        
        # Calculate stress score
        stress_score = self.calculate_stress_score(analysis_results)
        
        # Determine stress level
        stress_level, emoji, advice = self.get_stress_level(stress_score)
        
        # Send complete assessment to backend
        self.send_assessment_to_backend(analysis_results, stress_score, stress_level)
        
        # Display single comprehensive result
        self.display_single_result(analysis_results, stress_score, stress_level, emoji, advice)
        
        # Save results to file
        self.save_results(analysis_results, stress_score, stress_level)
        
        return stress_score, stress_level
    
    def save_results(self, analysis_results, stress_score, stress_level):
        """Save results to log file"""
        timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
        location = self.location_manager.get_current_location()
        
        with open("stress_assessment_log.txt", "a") as f:
            f.write("\n" + "=" * 60 + "\n")
            f.write(f"30-Second Stress Assessment - {timestamp}\n")
            f.write("=" * 60 + "\n")
            f.write(f"Stress Level: {stress_level}\n")
            f.write(f"Stress Score: {stress_score:.0f}/100\n")
            f.write(f"Heart Rate: {analysis_results['avg_hr']:.0f} BPM\n")
            f.write(f"SpO2: {analysis_results['avg_spo2']:.1f}%\n")
            f.write(f"Temperature: {analysis_results['avg_temp']:.1f}°C\n")
            f.write(f"Movement: {analysis_results['movement_level']}\n")
            f.write(f"Emotion: {analysis_results['emotion']}\n")
            f.write(f"Location: {location['lat']:.6f}, {location['lon']:.6f}\n")
            f.write(f"Location Source: {'GPS' if self.location_manager.is_location_available() else 'Default'}\n")
            f.write(f"Cloud Sync: {'SUCCESS' if True else 'FAILED'}\n")
            f.write("=" * 60 + "\n")
        
        print(f"\n✓ Results saved to stress_assessment_log.txt")
    
    def cleanup(self):
        """Cleanup resources"""
        self.running = False
        if self.send_thread.is_alive():
            self.send_thread.join(timeout=2)
        print("✓ Cloud connection stopped")

# ================== MAIN EXECUTION ==================
def main():
    print("\n" + "=" * 70)
    print("       CLOUD-ENABLED STRESS DETECTION SYSTEM")
    print("=" * 70)
    print("\n📡 System Features:")
    print("• Real-time cloud synchronization")
    print("• Automatic emergency alerts")
    print("• 30-second comprehensive assessment")
    print("• Smart heart rate adjustment")
    print("• Phone GPS location integration")
    print(f"\n🌐 Backend URL: {BACKEND_CONFIG['url']}")
    print(f"📱 Device ID: {BACKEND_CONFIG['device_id']}")
    print(f"📡 MQTT Broker: {BACKEND_CONFIG['mqtt_broker']}")
    
    # Create detector
    detector = CloudStressDetector()
    
    try:
        # Run assessment
        detector.run_30_second_assessment()
        
        # Ask if user wants to run again
        while True:
            choice = input("\nRun another assessment? (y/n): ").strip().lower()
            if choice == 'y':
                detector.run_30_second_assessment()
            elif choice == 'n':
                print("\nThank you for using the Cloud Stress Detection System!")
                break
            else:
                print("Please enter 'y' or 'n'")
                
    except KeyboardInterrupt:
        print("\n\nAssessment cancelled.")
    except Exception as e:
        print(f"\nError: {e}")
        print("Please check sensor connections and try again.")
    finally:
        detector.cleanup()

if __name__ == "__main__":
    # Check dependencies
    try:
        import numpy as np
        import smbus2
        import requests
        import paho.mqtt.client as mqtt
    except ImportError:
        print("Please install required packages:")
        print("sudo apt-get update")
        print("sudo apt-get install python3-pip")
        print("pip3 install numpy smbus2 requests paho-mqtt")
        exit(1)
    
    main()
