import json,tempfile,unittest
from pathlib import Path
from PIL import Image
from prepare import prepare
class DatasetTest(unittest.TestCase):
    def test_export_fixture(self):
        # Synthetic blank frames are ONLY fixtures to check file output and split logic.
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);raw=root/'raw';ann=root/'annotations';out=root/'dataset'
            for i in range(5):
                rel=Path(f'session{i}/entry/frame.jpg');(raw/rel).parent.mkdir(parents=True);(ann/rel).parent.mkdir(parents=True)
                Image.new('RGB',(120,80),(i*40,10,30)).save(raw/rel)
                (ann/rel.with_suffix('.json')).write_text(json.dumps({'image':rel.as_posix(),'group':rel.parts[0],'camera':'entry','objects':[{'class':'car','box':[0,0,120,80]},{'class':'plate1','box':[20,20,90,43],'text':f'93A1234{i}'}]}))
            prepare(raw,ann,out)
            datasets=[json.loads((out/f'{s}.json').read_text()) for s in ('train','val','test')]
            self.assertEqual(sum(map(len,datasets)),5)
            self.assertEqual(len(set(r['group'] for ds in datasets for r in ds)),5)
            self.assertTrue((out/'data.yaml').exists())
            self.assertTrue((out/'ocr_test.csv').exists())
if __name__=='__main__':unittest.main()
