#!/bin/bash
# the wide photos' tiles against the close-ups shrunk to about the tiles' scale: plain SIFT, fresh database
rm -f /work/small.db
colmap4 feature_extractor --database_path /work/small.db --image_path /j/small --ImageReader.camera_model SIMPLE_RADIAL --ImageReader.single_camera 0 --FeatureExtraction.num_threads 8 --FeatureExtraction.use_gpu 1 > /work/small-extract.log 2>&1
echo "extract exit $?"
colmap4 matches_importer --database_path /work/small.db --match_list_path /work/small-pairs.txt --match_type pairs --FeatureMatching.guided_matching 1 --FeatureMatching.use_gpu 1 --TwoViewGeometry.min_num_inliers 12 > /work/small-match.log 2>&1
echo "match exit $?"
