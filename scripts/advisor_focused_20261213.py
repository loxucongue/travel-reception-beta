"""Correct the sales projection without changing products, input fixtures or budget."""
from beta.catalog_release import compile_catalog_release
from scripts.advisor_flash_20261213 import BASE, freeze, read
from scripts.advisor_scoped_20261213 import scoped


def revised():
    current = scoped()
    original = BASE/'validation/initial'
    config = current['config']
    if (config != read(original/'D/configuration.json') or current['catalog'] != read(original/'D/catalog.json')
            or current['model_spec'] != read(original/'manifest.json')['model_spec']):
        raise ValueError('Unexpected changes outside the projection')
    method = config['scoped_methods']['sales_consultation']
    method['instructions'] = method['instructions'].replace(
        '改口只更新相關條件，區分當地行程、前後交通與回到家的期限，日期交工具算。若有衝突說清假設，問最影響安排的一點。',
        '改口保留原動作和期限。說要回去、沒說回到哪或從哪出發，先記 return、不填地點。用假設試排，先釐清返程界線再說能否接上。當地接送算哪天依逐日安排，日期交工具算。'
    ).replace('同行未必同住。','同行未必同住，除了人數還要知道住房偏好才有依據談房差。詢問人數的理由必須適用於正在講的那一種團。')
    method['evidence'][0]['pointer']='sales_continuity'
    return compile_catalog_release(config,current['catalog'],trial=True)


if __name__=='__main__':
    freeze('validation','focused',read(BASE/'validation/initial/cases.json'),revised())
