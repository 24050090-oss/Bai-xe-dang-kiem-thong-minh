import unittest
from plates import normalize,display
class TestPlates(unittest.TestCase):
    def test_variants(self):
        for x in ['93A12345','93A-123.45','93A123.45','93a12345','93a123.45','93 A 123 45']:
            self.assertEqual(normalize(x),'93A12345')
            self.assertEqual(display(x),'93A-123.45')
    def test_no_guessing(self):
        for x in ['93A1234','93A12O45','93@12345','93AA12345',None,'93A123456']:
            self.assertIsNone(normalize(x))
if __name__=='__main__':unittest.main()
