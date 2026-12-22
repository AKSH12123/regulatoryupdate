import json, pathlib
p=pathlib.Path(__file__).resolve().parent/'data/records.json'
r=json.loads(p.read_text()); known={x['url'].split('?')[0] for x in r}
def add(t,reg,name,date,url,status,company='',fei='',location='',notes=''):
 url=url.split('?')[0]
 if url in known:return
 known.add(url);r.append(dict(type=t,regulator=reg,company=company or (name if t!='Guideline' else ''),title=name,date=date,status=status,url=url,source=('FDA primary Form 483 PDF' if t=='Form 483' else 'FDA official warning letter' if t=='Warning Letter' else 'Regulator primary guidance'),country='India' if t!='Guideline' else '',fei=fei,location=location,notes=notes))
w='https://www.fda.gov/inspections-compliance-enforcement-and-criminal-investigations/warning-letters/'
for company,code,date,slug,fei,location in [
('Natco Pharma Limited','672564','2024-04-08','natco-pharma-limited-672564-04082024','3004540906','Telangana'),
('Brassica Pharma Pvt. Ltd.','679005','2024-07-11','brassica-pharma-pvt-ltd-679005-07112024','3014129013','Maharashtra'),
('Eugia Pharma Specialities Limited','681905','2024-08-15','eugia-pharma-specialities-limited-681905-08152024','3008461619','Telangana - Unit III'),
('Zydus Lifesciences Limited','685224','2024-08-29','zydus-lifesciences-limited-685224-08292024','3013712903','Gujarat'),
('Unexo Lifesciences Private Limited','688163','2024-11-06','unexo-lifesciences-private-limited-688163-11062024','3013514280','Delhi'),
('Indoco Remedies Limited','691594','2024-12-16','indoco-remedies-limited-691594-12162024','3005124189','Goa'),
('Aspen Biopharma Labs Private Limited','698665','2025-03-05','aspen-biopharma-labs-private-limited-698665-03052025','3012796281','Telangana'),
('Healwell Homeo Private Limited','706206','2025-06-12','healwell-homeo-private-limited-706206-06122025','3028192440','Gujarat'),
('Kenil Healthcare Private Limited','704786','2025-06-12','kenil-healthcare-private-limited-704786-06122025','3022380309','Gujarat'),
('Glenmark Pharmaceuticals Limited','708270','2025-07-11','glenmark-pharmaceuticals-limited-708270-07112025','3008565058','Madhya Pradesh'),
('Shiva Analyticals Private Limited','707857','2025-07-23','shiva-analyticals-private-limited-707857-07232025','3006192929','Karnataka'),
('Amneal Pharmaceuticals LLC (India facility)','709894','2025-08-27','amneal-pharmaceuticals-llc-709894-08272025','3018907202','Gujarat'),
('Gopaldas Visram & Co., Ltd.','721755','2026-06-02','gopaldas-visram-co-ltd-721755-06022026','3009565091','Maharashtra'),
('Umendra Life Sciences Private Limited','721752','2026-06-02','umendra-life-sciences-private-limited-721752-06022026','3035187076','Gujarat'),
('Wizcure Pharmaa Private Limited','726378','2026-06-24','wizcure-pharmaa-private-limited-726378-06242026','3030304532','Rajasthan'),
('Eugia Pharma Specialities Limited','730469','2026-08-13','eugia-pharma-specialities-limited-730469-08132026','3011960448','Telangana - Unit I')]:
 add('Warning Letter','USFDA',company+' - '+code,date,w+slug,'Issued',company,fei,location)
m='https://www.fda.gov/media/'
for name,date,media,fei,location in [
('Brassica Pharma Pvt Ltd','2024-01-19','180327','3014129013','Thane, Maharashtra'),
('Eugia Pharma Specialities Limited - Unit III','2024-02-02','176315','3008461619','Sangareddy, Telangana'),
('Jubilant Generics Limited','2024-02-02','177529','3006895982','Roorkee, Uttarakhand'),
('Zydus Lifesciences Limited - Matoda','2024-03-27','177746','3007621329','Matoda, Gujarat'),
('Eugia Steriles Private Limited','2024-04-02','177845','','Anakapalli, Andhra Pradesh'),
('Biocon Biosphere Limited','2024-06-14','180112','3022125340','Visakhapatnam, Andhra Pradesh'),
('Cipla Limited - Goa','2024-06-21','179606','3004081307','Verna, Goa'),
('Glenmark Pharmaceuticals Ltd - Pithampur','2025-02-14','185699','3008565058','Pithampur, Madhya Pradesh'),
('Amneal Pharmaceuticals Private Limited - Matoda','2025-05-12','196371','3029456823','Matoda, Gujarat'),
('Sun Pharmaceutical Industries Ltd - Halol','2025-06-13','187479','3002809586','Halol, Gujarat'),
('Zydus Lifesciences Limited - Baddi','2025-08-13','189399','3005430968','Baddi, Himachal Pradesh'),
('Ritsa Pharma Private Limited','2025-09-05','195286','3025926685','Hyderabad, Telangana'),
('Aurobindo Pharma Ltd - Unit XII','2025-09-05','189107','','Bachupally, Telangana'),
('Hetero Labs Limited - Unit IX','2025-09-26','189250','3009093782','Narasapuram, Andhra Pradesh'),
('Emcure Pharmaceuticals Limited - Sanand','2026-05-15','194060','','Sanand, Gujarat'),
('Shilpa Medicare Limited - Unit VI','2026-05-29','195303','3018694237','Bengaluru, Karnataka'),
("Dr. Reddy's Laboratories Ltd - Bachupally",'2026-06-25','196272','3014250111','Bachupally, Telangana'),
('Wanbury Limited - Tanuku','2026-07-17','196412','','Tanuku, Andhra Pradesh')]:
 add('Form 483','USFDA',name+' | FDA Form 483',date,m+media+'/download','Published PDF',name,fei,location,notes='Individual Form 483 directly published by FDA; date is Form 483 issue date.')
g='https://www.fda.gov/regulatory-information/search-fda-guidance-documents/'
for title,date,slug,status,notes in [
('Responding to FDA Form 483 Observations at the Conclusion of a Drug CGMP Inspection','2026-03-09','responding-fda-form-483-observations-conclusion-drug-cgmp-inspection','Draft','Draft, not for implementation'),
('Stability Considerations for Drug Substances, Drug Products, and Associated Labeling Statements','2026-12-15','stability-considerations-drug-substances-drug-products-and-associated-labeling-statements','Draft','Draft, not for implementation'),
('Providing Submissions in Electronic Format: Postmarketing Safety Reports','2026-12-07','providing-submissions-electronic-format-postmarketing-safety-reports-0','Draft','Draft revision'),
('Medical Gases: Current Good Manufacturing Practice','2025-11-28','medical-gases-current-good-manufacturing-practice','Draft','Draft; not for implementation'),
('Control of Nitrosamine Impurities in Human Drugs','2024-08-30','control-nitrosamine-impurities-human-drugs','Final','Revised final guidance'),
('Q8, Q9, and Q10 Questions and Answers (R5)','2026-05-29','q8-q9-and-q10-questions-and-answers-r5','Final','ICH Quality'),
('E6 (R3) Good Clinical Practice: Annex 2','2026-12-02','e6r3-good-clinical-practice-annex-2','Final','ICH GCP'),
('Statistical Approaches to Establishing Bioequivalence','2026-05-28','statistical-approaches-establishing-bioequivalence','Final','Generic drugs'),
('Assessing Adhesion With Transdermal and Topical Delivery Systems for ANDAs','2026-07-30','assessing-adhesion-transdermal-and-topical-delivery-systems-andas','Final','Generic drugs'),
('Potency Assurance for Cellular and Gene Therapy Products','2026-11-02','guidance-industry-potency-assurance-cellular-and-gene-therapy-products','Final','Biologics')]:
 add('Guideline','USFDA',title,date,g+slug,status,notes=notes)
r.sort(key=lambda x:(x.get('date') or '',x['title']),reverse=True);p.write_text(json.dumps(r,indent=2,ensure_ascii=False)+'\n')
from collections import Counter
print(len(r),Counter(x['type'] for x in r))
