SELECT json_build_object('cluster_regions', coalesce(json_agg(json_build_object('region', region, 'zones', zones)), '[]')) FROM [SHOW REGIONS FROM CLUSTER];
