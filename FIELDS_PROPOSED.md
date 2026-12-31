# Proposed fields: post-mortem, toxicology, ballistics

For the owner's approval. **No form was built.** In CaseLens all three still say "not yet supported".

Every field below names a source and the page of the PDF where I read it, on 31 December 2026. Page means the
page of the PDF file. Labels are our own short names, not quotes. Nothing here claims compliance with a source.

"Needed" means marked with * on the form. As on the other forms, an empty needed field reads "not recorded" and
stops nothing. Only a control stops a release, by this project's own rule.

The six common fields (method, instrument, instrument ID, calibration date, calibration due date, observations;
ISO/IEC 17025:2017) are on every form already and are not repeated here. **They fit a post-mortem badly**: see
question 2.

## Sources

| Short name | Document | Status |
|---|---|---|
| NHRC | [National Human Rights Commission, India: Model Post-Mortem Report Form, Annexure I](https://thrc.tripura.gov.in/sites/default/files/2023-10/Guidelines-CDRC.pdf), in a booklet on custodial deaths | A copy on the site of the Tripura commission. It was written for deaths in custody. I did not check whether the NHRC has a newer form |
| Minnesota | [Minnesota Protocol on the Investigation of Potentially Unlawful Death (2016)](https://humanrightscommission.house.gov/sites/evo-subsites/humanrightscommission.house.gov/files/documents/MinnesotaProtocolInvestigationPotentiallyUnlawfulDeath2016%281%29.pdf) | This copy is marked "advance version". Compare it with the published one before use |
| 053 | [ANSI/ASB Standard 053, 1st Ed. 2020, Report Content in Forensic Toxicology](https://www.aafs.org/sites/default/files/media/documents/053_Std_e1-Withdrawal.pdf) | **Being withdrawn.** Its publisher has merged it into 037 |
| 037 draft | [ASB Standard 037, 2nd Ed., ballot draft of 2025](https://www.aafs.org/sites/default/files/media/documents/037_Std_e2_Ballot01.pdf) | **A draft.** I did not find a final version |
| 054 | [ANSI/ASB Standard 054, 1st Ed. 2021, Quality Control Program in Forensic Toxicology](https://www.aafs.org/sites/default/files/media/documents/054_Std_e1.pdf) | Published. I did not check for a newer edition |
| 093 | [ANSI/ASB Standard 093, 1st Ed. 2020, Examination and Testing of Firearms](https://www.aafs.org/sites/default/files/media/documents/093_Std_e1.pdf) | Published. I did not check for a newer edition |
| 096 | [ANSI/ASB Standard 096, 1st Ed. 2022, Examination and Documentation of Ammunition](https://www.aafs.org/sites/default/files/media/documents/096_Std_e1.pdf) | Published. I did not check for a newer edition |

The five ASB documents are American. I found no Indian source with a field list for toxicology or ballistics, and
did not search for one thoroughly.

## 1. Post-mortem

| Field | Kind | Needed | Source and page |
|---|---|---|---|
| Post-mortem report number | text | yes | NHRC, page 8 |
| Body and inquest papers received | date and time | yes | NHRC, page 8 |
| Autopsy started | date and time | yes | NHRC, page 8 |
| Autopsy completed | time | yes | NHRC, page 8 |
| Age (approximate) and sex | text | yes | NHRC, page 8, item 2 |
| Height and weight | text, with units | yes | NHRC, page 9, A 1 and 2 |
| Physique | text | no | NHRC, page 9, A 3 |
| Identification features, if unidentified | lines | no | NHRC, page 9, A 4 |
| Clothes worn | lines | yes | NHRC, page 9, A 5 |
| Post-mortem changes seen at the inquest | lines | yes | NHRC, page 9, A 6 a |
| Post-mortem changes seen at the autopsy | lines | yes | NHRC, page 10, A 6 b |
| External appearance, eyes and natural orifices | lines | yes | NHRC, page 10, A 7 |
| External injuries: type, shape, size, place, fresh or old | lines | yes | NHRC, page 10, B; Minnesota, page 57, paragraph 272 |
| Head | lines | yes | NHRC, page 11, C 1 |
| Neck | lines | yes | NHRC, page 11, C 2 |
| Chest | lines | yes | NHRC, pages 11 and 12, C 3 |
| Abdomen and pelvis | lines | yes | NHRC, page 12, C 4 |
| Spinal column and cord, where opened | lines | no | NHRC, page 13, C 5 |
| Specimens collected, and the preservative | lines | yes | NHRC, page 13 |
| Results of special tests | lines | no | Minnesota, page 57, paragraph 268 |
| Probable time since death, in the doctor's words | lines | yes | NHRC, page 13, opinion i |
| Cause of death, in the doctor's words | lines | yes | NHRC, page 13, opinion ii a and b; Minnesota, page 57, paragraph 268 |

**Left out on purpose:**
- Name of the deceased, father's or spouse's name, address, names of police and relatives (NHRC, pages 8 and 9).
  CaseLens holds made-up data, and case codes do this job.
- "Manner of causation of injuries", and whether the injuries were enough to cause death (NHRC, page 13, opinion ii
  d and e). The source has them. They come closest to saying what somebody did, so I propose that the doctor writes
  them in the typed conclusion, if at all, and that no field asks for them. This is your decision: question 3.
- Body diagrams (NHRC, from page 15). The form engine has no drawings.

## 2. Toxicology

Where 053 and the 037 draft both have a field, both are named, so that the field survives the withdrawal of 053.

| Field | Kind | Needed | Source and page |
|---|---|---|---|
| Specimen tested, and its type | text | yes | 053, 4.2 d, page 6; 037 draft, 5.2.1 a 7, page 7 |
| Date the specimen was received | date | yes | 053, 4.2 e, page 6; 037 draft, 5.2.1 a 8, page 7 |
| Date and time the specimen was collected | text | no | 053, 4.3 e, page 6; 037 draft, 5.4.1 a 4, page 10 |
| Container | text | no | 053, 4.3 c, page 6; 037 draft, 5.4.1 a 2, page 9 |
| Amount received, with its unit | text | no | 053, 4.3 d, page 6; 037 draft, 5.4.1 a 3, page 10 |
| Condition of the specimen, if it could affect the test | lines | no | 053, 4.4 and 4.5, page 6; 037 draft, 5.2.1 c 2, page 8 |
| Substances or classes tested for | lines | yes | 053, 5.1 a and 5.2, page 7; 037 draft, 5.2.1 b 2, page 7 |
| Technique for each | lines | yes | 053, 5.1 b, page 7; 037 draft, 5.2.1 b 2, page 8 |
| Reporting limit or limit of detection | lines | yes | 053, 5.1 c, page 7; 037 draft, 5.2.1 b 2, page 8 |
| Result for each, with its unit | lines | yes | 053, 5.2 to 5.6, page 7; 037 draft, 5.2.1 b 2, pages 7 and 8 |
| Still to be confirmed | lines | no | 053, 5.3, page 7 |
| Measurement uncertainty, for an amount | text | no | 053, 5.5, page 7; 037 draft, 5.2.1 c 5, page 8 |
| Batch | text | yes | 054, 8.1 b, page 14. It says that each batch has controls; naming the batch is our reading |
| Negative control | control | yes | 054, 8.1 b, page 14 |
| Positive control | control | yes | 054, 8.1 b, page 14 |
| High positive control, for an amount | control | yes | 054, 8.2.5 c, page 16 |
| Process control | control | yes | 054, 8.1 c, page 14, only where the procedure needs one |
| Limitations of the method | lines | no | 037 draft, 5.2.1 c 7, page 8. **Draft only** |

The control fields would work as on the DNA form: failed or not recorded stops the release, and "not applicable"
needs a reason. 054 says that a laboratory sets its own rules for accepting controls (8.1 d, page 15). The stop is
this project's rule.

**Left out on purpose:** the subject's name, sex and date of birth (053, page 6), and interpretive information such
as the usual effects of a drug (053, section 8, page 8), which is not a recorded fact of the examination.

## 3. Ballistics

A firearm and ammunition have different fields. The sources treat them apart, so I propose two forms.

### 3a. Firearm

| Field | Kind | Needed | Source and page |
|---|---|---|---|
| Condition of the packaging as received | text | yes | 093, 4.4.1, page 7 |
| Condition of the firearm as received | lines | yes | 093, 4.5.1, page 7 |
| Foreign or trace material on it | lines | yes | 093, 4.5.2, page 7 |
| Make or manufacturer | text | yes | 093, 4.6.1 a, page 7 |
| Type of firearm | text | yes | 093, 4.6.1 b, page 7 |
| Model | text | yes | 093, 4.6.1 c, page 7 |
| Calibre or gauge | text | yes | 093, 4.6.1 d, page 7 |
| Serial number | text | yes | 093, 4.6.1 e, page 7 |
| Condition of the bore | text | yes | 093, 4.6.4, page 8 |
| Rifling: type, number of lands and grooves, direction of twist | text | no | 093, 4.6.5, page 8, for rifled barrels |
| Cylinder: capacity and direction, for a revolver | text | no | 093, 4.6.6, page 8 |
| Chamber length and choke, for a shotgun | text | no | 093, 4.6.7, page 8 |
| Safety mechanisms | text | yes | 093, 4.6.8, page 8 |
| Magazine and ammunition present or not | text | yes | 093, 4.6.9 and 4.6.10, page 9 |
| Barrel and overall length, with units | text | no | 093, 4.7, page 9 |
| Mechanical function | lines | yes | 093, 4.8, page 9 |
| Trigger pull, with its unit | text | no | 093, 4.9, page 10, which leaves the need to the laboratory |
| Parts replaced for testing | lines | no | 093, 4.10.1, page 10 |
| Test firing: method and ammunition | lines | no | 093, 4.11, page 10 |

### 3b. Ammunition, cartridge case or bullet

096 says that the documentation "may include" these "as appropriate", so only the first is proposed as needed.

| Field | Kind | Needed | Source and page |
|---|---|---|---|
| What the item is (unfired, fired case, fired bullet) | text | yes | 096, 4.6.1, 4.6.3 to 4.6.5, pages 7 to 9 |
| Headstamp | text | no | 096, 4.6.1 and 4.6.3, pages 7 and 8 |
| Calibre or gauge | text | no | 096, 4.6.1 and 4.6.3, pages 7 and 8 |
| Manufacturer or marketer | text | no | 096, 4.6.1 and 4.6.3, pages 7 and 8 |
| Ignition system | text | no | 096, 4.6.1 and 4.6.3, pages 7 and 8 |
| Composition and finish | text | no | 096, 4.6.1, 4.6.3 and 4.6.5, pages 7 to 9 |
| Toolmarks seen | lines | no | 096, 4.6.1 and 4.6.3, pages 7 and 8 |
| Bullet: diameter and weight, with units | text | no | 096, 4.6.5, page 9 |
| Bullet: land and groove impressions, direction of twist | text | no | 096, 4.6.5, page 9 |
| Damage | lines | no | 096, 4.6.1 to 4.6.5, pages 7 to 9 |
| Foreign material | lines | no | 096, 4.6.5, page 9 |

**Left out on purpose:** any conclusion that a bullet or case came from a firearm. That is a comparison. It would
belong in the comparison register with its own approval, not on this form.

**No control field:** neither 093 nor 096 names a control, so none is invented. A ballistics result would have no
release stop of its own.

## What I need from you

1. **Which forms, if any, should be built?** Post-mortem has the best Indian source. Toxicology rests partly on a
   draft and on a standard that is being withdrawn. Ballistics rests on published American standards.
2. **May the post-mortem form leave out the instrument and calibration fields?** Every form has them now, and most
   of them mean nothing for an autopsy. They would read "not recorded" each time.
3. **Should the post-mortem form ask how injuries were caused, and whether they were enough to cause death?** I
   suggest not, for the reason given above.
4. **What is the exhibit for a post-mortem?** CaseLens has no "body" exhibit type. I suggest that the form belongs
   to tissue or specimen exhibits only, or that you name a new type.
5. **Should toxicology wait** until the final 2nd edition of ASB 037 is published?
