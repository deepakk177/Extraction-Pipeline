import os
import sys
import unittest
from pathlib import Path

# Add src/ to path so we can import modules
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from utils.helpers import normalize_name, generate_uuid, get_similarity
from utils.parsers import parse_guideline_txt

class TestETLPipeline(unittest.TestCase):
    
    def test_normalize_name(self):
        self.assertEqual(normalize_name("  Vanilla Extract  "), "vanilla extract")
        self.assertEqual(normalize_name("Coloring   Agent"), "coloring agent")
        self.assertEqual(normalize_name(""), "")
        
    def test_generate_uuid(self):
        uuid1 = generate_uuid("Vanilla")
        uuid2 = generate_uuid("vanilla")
        uuid3 = generate_uuid("Chocolate")
        
        self.assertEqual(uuid1, uuid2)
        self.assertNotEqual(uuid1, uuid3)
        self.assertEqual(len(uuid1), 36)
        
    def test_get_similarity(self):
        score1 = get_similarity("Pea Protein Isolate", "Pea Protein")
        score2 = get_similarity("Vanilla", "Vanilla")
        score3 = get_similarity("Apple", "Orange")
        
        self.assertTrue(score1 > 50.0)
        self.assertEqual(score2, 100.0)
        self.assertTrue(score3 < 40.0)
        
    def test_parse_guideline_txt(self):
        guideline_content = """GUIDELINE DOCUMENT ID: GD-001
OPERATION: Twin-screw cold extrusion of protein bar formulations.
EQUIPMENT: Werner & Pfleiderer ZSK 25 twin-screw extruder.
PARAMETERS:
  - Screw Speed: 150 RPM
  - Feed Rate: 10 kg/hr
  - Barrel Temperature: Zone 1 (25C), Zone 2 (30C), Zone 3 (32C), Die (35C)
  - Pressure: 15 bar
PROCEDURE: Mix whey protein isolate and oat flour in dry feed hopper...
VERSION: 1.0"""
        # Save temp file for testing
        temp_path = Path(__file__).resolve().parent / "temp_guideline.txt"
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(guideline_content)
            
        try:
            data = parse_guideline_txt(str(temp_path))
            self.assertEqual(data["guideline_id"], "GD-001")
            self.assertEqual(data["operation"], "Twin-screw cold extrusion of protein bar formulations.")
            self.assertEqual(data["equipment"], "Werner & Pfleiderer ZSK 25 twin-screw extruder.")
            self.assertEqual(data["parameters"]["speed_rpm"], 150)
            self.assertEqual(data["parameters"]["pressure_bar"], 15)
            self.assertEqual(data["parameters"]["feed_rate_kghr"], 10)
        finally:
            if temp_path.exists():
                os.remove(temp_path)

if __name__ == "__main__":
    unittest.main()
