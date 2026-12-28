# -*- coding: utf-8 -*-
"""
Module Tracking đa đối tượng (ByteTrack-style) & Đánh giá ROI Ô đỗ (Mục 6, 11, 12, 17).
- Duy trì Track ID liên tục cho phương tiện và biển số.
- Hỗ trợ trạng thái biển số bị che khuất (giữ biển đã xác nhận trước đó, không tạo biển giả).
- Đánh giá chiếm dụng ô đỗ qua 4 Polygon ROI dựa trên ground-contact point, tỷ lệ giao cắt, thời gian đứng ổn định và xác nhận đa khung hình.
"""

from dataclasses import dataclass, field
import time
from typing import Dict, List, Optional, Tuple

import numpy as np
from scipy.optimize import linear_sum_assignment
from shapely.geometry import Point, Polygon

from smart_parking.plate_normalizer import MultiFramePlateConsensus


def compute_iou(box_a: Tuple[float, float, float, float], box_b: Tuple[float, float, float, float]) -> float:
    """Tính IoU giữa 2 bounding box dạng (x1, y1, x2, y2) normalized."""
    ax1, ay1, ax2, ay2 = box_a
    bx1, by1, bx2, by2 = box_b
    ix1 = max(ax1, bx1)
    iy1 = max(ay1, by1)
    ix2 = min(ax2, bx2)
    iy2 = min(ay2, by2)
    iw = max(0.0, ix2 - ix1)
    ih = max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0.0:
        return 0.0
    area_a = max(1e-9, (ax2 - ax1) * (ay2 - ay1))
    area_b = max(1e-9, (bx2 - bx1) * (by2 - by1))
    return inter / (area_a + area_b - inter)


@dataclass
class TrackState:
    track_id: int
    bbox: Tuple[float, float, float, float]  # x1, y1, x2, y2 normalized
    score: float
    cls_name: str = "CAR"
    velocity: Tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    age: int = 1
    hits: int = 1
    time_since_update: int = 0
    last_seen_ts: float = field(default_factory=time.time)
    confirmed_plate_canonical: str = ""
    confirmed_plate_display: str = ""
    plate_confidence: float = 0.0
    plate_occluded: bool = False
    plate_miss_frames: int = 0
    assigned_slot: str = ""

    def predict(self):
        vx1, vy1, vx2, vy2 = self.velocity
        x1, y1, x2, y2 = self.bbox
        self.bbox = (
            max(0.0, min(1.0, x1 + vx1 * 0.5)),
            max(0.0, min(1.0, y1 + vy1 * 0.5)),
            max(0.0, min(1.0, x2 + vx2 * 0.5)),
            max(0.0, min(1.0, y2 + vy2 * 0.5)),
        )
        self.age += 1
        self.time_since_update += 1

    def update(self, new_bbox: Tuple[float, float, float, float], score: float, now_ts: float):
        self.velocity = (
            new_bbox[0] - self.bbox[0],
            new_bbox[1] - self.bbox[1],
            new_bbox[2] - self.bbox[2],
            new_bbox[3] - self.bbox[3],
        )
        self.bbox = new_bbox
        self.score = float(score)
        self.hits += 1
        self.time_since_update = 0
        self.last_seen_ts = now_ts


class ByteTracker:
    """
    ByteTrack hai giai đoạn:
      1. Khớp các detection độ tin cậy cao (>= high_thresh) với toàn bộ track đang hoạt động.
      2. Khớp các detection độ tin cậy thấp (>= low_thresh) với các track chưa khớp (chống mất dấu khi mờ/khuất nhẹ).
    """

    def __init__(
        self,
        high_thresh: float = 0.45,
        low_thresh: float = 0.15,
        iou_thresh: float = 0.25,
        max_lost_frames: int = 30,
    ):
        self.high_thresh = float(high_thresh)
        self.low_thresh = float(low_thresh)
        self.iou_thresh = float(iou_thresh)
        self.max_lost_frames = int(max_lost_frames)
        self._next_id = 1
        self.tracks: Dict[int, TrackState] = {}
        self.plate_consensus = MultiFramePlateConsensus()

    def _match_stage(
        self,
        track_ids: List[int],
        detections: List[Dict],
        iou_threshold: float,
    ) -> Tuple[List[Tuple[int, int]], List[int], List[int]]:
        if not track_ids or not detections:
            return [], list(track_ids), list(range(len(detections)))

        cost = np.ones((len(track_ids), len(detections)), dtype=np.float32)
        for ti, tid in enumerate(track_ids):
            tb = self.tracks[tid].bbox
            tcx, tcy = (tb[0] + tb[2]) / 2.0, (tb[1] + tb[3]) / 2.0
            for di, det in enumerate(detections):
                db = det["bbox"]
                iou = compute_iou(tb, db)
                dcx, dcy = (db[0] + db[2]) / 2.0, (db[1] + db[3]) / 2.0
                dist = float(np.hypot(tcx - dcx, tcy - dcy))
                # Kết hợp IoU và khoảng cách tâm để giữ Track ID ổn định ngay cả khi camera rung nhẹ
                sim = iou + max(0.0, 0.25 - dist) * 0.6
                cost[ti, di] = 1.0 - min(1.0, sim)

        row_ind, col_ind = linear_sum_assignment(cost)
        matched, unmatched_tracks, unmatched_dets = [], set(track_ids), set(range(len(detections)))
        for r, c in zip(row_ind, col_ind):
            tid = track_ids[r]
            iou = compute_iou(self.tracks[tid].bbox, detections[c]["bbox"])
            tcx, tcy = (self.tracks[tid].bbox[0] + self.tracks[tid].bbox[2]) / 2.0, (self.tracks[tid].bbox[1] + self.tracks[tid].bbox[3]) / 2.0
            dcx, dcy = (detections[c]["bbox"][0] + detections[c]["bbox"][2]) / 2.0, (detections[c]["bbox"][1] + detections[c]["bbox"][3]) / 2.0
            dist = float(np.hypot(tcx - dcx, tcy - dcy))
            if iou >= iou_threshold or dist <= 0.12:
                matched.append((tid, c))
                unmatched_tracks.discard(tid)
                unmatched_dets.discard(c)
        return matched, sorted(unmatched_tracks), sorted(unmatched_dets)

    def update(self, detections: List[Dict], now_ts: Optional[float] = None) -> List[TrackState]:
        """
        detections: list of {"bbox": (x1, y1, x2, y2), "conf": float, "cls_name": str}
        """
        ts = now_ts if now_ts is not None else time.time()
        for t in self.tracks.values():
            t.predict()

        high_dets = [d for d in detections if d.get("conf", 0.0) >= self.high_thresh]
        low_dets = [d for d in detections if self.low_thresh <= d.get("conf", 0.0) < self.high_thresh]

        all_tids = list(self.tracks.keys())
        matched_hi, rem_tids, rem_hi_dets = self._match_stage(all_tids, high_dets, self.iou_thresh)
        for tid, di in matched_hi:
            d = high_dets[di]
            self.tracks[tid].update(d["bbox"], d["conf"], ts)

        matched_lo, rem_tids, _ = self._match_stage(rem_tids, low_dets, max(0.15, self.iou_thresh * 0.7))
        for tid, di in matched_lo:
            d = low_dets[di]
            self.tracks[tid].update(d["bbox"], d["conf"], ts)

        # Tạo track mới cho detection độ tin cậy cao chưa được ghép
        for di in rem_hi_dets:
            d = high_dets[di]
            tid = self._next_id
            self._next_id += 1
            self.tracks[tid] = TrackState(
                track_id=tid,
                bbox=d["bbox"],
                score=float(d.get("conf", 0.0)),
                cls_name=d.get("cls_name", "CAR"),
                last_seen_ts=ts,
            )

        # Xóa các track mất dấu quá lâu
        expired = [tid for tid, t in self.tracks.items() if t.time_since_update > self.max_lost_frames]
        for tid in expired:
            self.tracks.pop(tid, None)
            self.plate_consensus.clear(tid)

        return sorted([t for t in self.tracks.values() if t.time_since_update == 0], key=lambda x: x.track_id)

    def attach_plate_observation(
        self,
        track_id: int,
        raw_ocr: Optional[str],
        ocr_conf: float,
        plate_visible: bool = True,
    ) -> Dict:
        """
        Gắn kết quả OCR biển số vào đúng Track ID, chống gán nhầm biển số giữa 2 xe,
        và xử lý trạng thái biển số bị che khuất (giữ thông tin đã xác nhận trước đó).
        """
        track = self.tracks.get(track_id)
        if not track:
            return {"confirmed": False, "status": "TRACK_NOT_FOUND"}

        if not plate_visible or not (raw_ocr or "").strip():
            track.plate_miss_frames += 1
            if track.confirmed_plate_canonical:
                track.plate_occluded = True
                return {
                    "confirmed": True,
                    "status": "OCCLUDED_RETAINED",
                    "canonical": track.confirmed_plate_canonical,
                    "display": track.confirmed_plate_display,
                    "occluded": True,
                    "avg_conf": track.plate_confidence,
                    "reason": "Biển số đang bị che khuất - giữ thông tin đã xác nhận trước đó",
                }
            return {
                "confirmed": False,
                "status": "UNCERTAIN",
                "canonical": "",
                "display": "",
                "occluded": not plate_visible,
                "avg_conf": 0.0,
                "reason": "Chưa đọc được biển số",
            }

        track.plate_miss_frames = 0
        track.plate_occluded = False
        res = self.plate_consensus.push(track_id, raw_ocr, ocr_conf)
        if res.get("confirmed"):
            # Bảo đảm một biển số không bị gán đồng thời cho 2 track đang hiển thị
            canon = res["canonical"]
            for other_tid, other in self.tracks.items():
                if other_tid != track_id and other.time_since_update == 0 and other.confirmed_plate_canonical == canon:
                    if other.plate_confidence >= res["avg_conf"]:
                        return {
                            "confirmed": False,
                            "status": "DUPLICATE_PLATE_CONFLICT",
                            "canonical": "",
                            "display": "",
                            "reason": f"Biển {res['display']} đang gắn cho Track {other_tid}",
                        }
                    other.confirmed_plate_canonical = ""
                    other.confirmed_plate_display = ""
            track.confirmed_plate_canonical = canon
            track.confirmed_plate_display = res["display"]
            track.plate_confidence = res["avg_conf"]
        return res | {"occluded": False}


class SlotOccupancyEvaluator:
    """
    Đánh giá trạng thái chiếm dụng 4 vùng ROI Polygon (P01..P04) theo Mục 12:
      - Kiểm tra bounding box phương tiện + điểm tiếp xúc mặt đất (bottom-center).
      - Tỷ lệ giao cắt diện tích xe nằm trong ROI >= min_overlap.
      - Độ ổn định thời gian (min_dwell_sec) và số khung hình liên tiếp (occupy_frames / vacate_frames)
        để không nhảy trạng thái khi xe đi ngang qua hoặc mất nhận diện 1-2 frame.
    """

    def __init__(
        self,
        polygons: Dict[str, List[Tuple[float, float]]],
        min_overlap: float = 0.35,
        occupy_frames: int = 5,
        vacate_frames: int = 8,
        min_dwell_sec: float = 2.0,
    ):
        self.polygons = {k: Polygon(pts) for k, pts in polygons.items() if len(pts) >= 3}
        self.min_overlap = float(min_overlap)
        self.occupy_frames = int(occupy_frames)
        self.vacate_frames = int(vacate_frames)
        self.min_dwell_sec = float(min_dwell_sec)

        self._state: Dict[str, Dict] = {
            sid: {
                "occupied": False,
                "present_streak": 0,
                "absent_streak": 0,
                "first_enter_ts": None,
                "track_id": None,
                "plate_canonical": "",
            }
            for sid in self.polygons
        }

    def evaluate(self, tracks: List[TrackState], now_ts: Optional[float] = None) -> Dict[str, Dict]:
        ts = now_ts if now_ts is not None else time.time()
        results = {}

        for sid, poly in self.polygons.items():
            best_track = None
            best_overlap = 0.0
            for t in tracks:
                x1, y1, x2, y2 = t.bbox
                car_poly = Polygon([(x1, y1), (x2, y1), (x2, y2), (x1, y2)])
                if not car_poly.is_valid or car_poly.area <= 1e-9:
                    continue
                # Điểm tiếp xúc mặt đất (tâm cạnh đáy bounding box)
                ground_pt = Point((x1 + x2) / 2.0, y1 + (y2 - y1) * 0.85)
                inter_area = poly.intersection(car_poly).area
                overlap_car = inter_area / car_poly.area
                overlap_slot = inter_area / max(1e-9, poly.area)
                overlap = max(overlap_car, overlap_slot)
                if (poly.contains(ground_pt) or overlap >= self.min_overlap) and overlap > best_overlap:
                    best_overlap = overlap
                    best_track = t

            st = self._state[sid]
            if best_track is not None and best_overlap >= self.min_overlap:
                st["absent_streak"] = 0
                st["present_streak"] += 1
                if st["first_enter_ts"] is None:
                    st["first_enter_ts"] = ts
                st["track_id"] = best_track.track_id
                if best_track.confirmed_plate_canonical:
                    st["plate_canonical"] = best_track.confirmed_plate_canonical
                dwell = ts - st["first_enter_ts"]
                if st["present_streak"] >= self.occupy_frames and dwell >= self.min_dwell_sec:
                    st["occupied"] = True
            else:
                st["present_streak"] = 0
                st["absent_streak"] += 1
                if st["absent_streak"] >= self.vacate_frames:
                    st["occupied"] = False
                    st["first_enter_ts"] = None
                    st["track_id"] = None
                    st["plate_canonical"] = ""

            results[sid] = {
                "occupied": st["occupied"],
                "overlap": round(best_overlap, 3),
                "present_streak": st["present_streak"],
                "absent_streak": st["absent_streak"],
                "track_id": st["track_id"],
                "plate_canonical": st["plate_canonical"],
            }
        return results
