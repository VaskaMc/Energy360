# Energy360 · Mühəndis üçün pilot qaydası

6 dekabr 2026 · [Canlı panel](http://127.0.0.1:8767/)

Repo kökündən `python -m uvicorn backend.main:app --host 127.0.0.1 --port 8767`. Oflayn görünüşdə siqnallar və yoxlama addımları açılır. Jurnal və mövsüm modeli server tələb edir.

## Tapıntıdan nəticəyə

1. Tapıntını seç. İstinad saatının sərf fərqini oxşar saatlardakı orta mütləq xəta ilə tutuşdur. Güclü siqnal üçün ən azı 15 uyğun saat və 3 qat fərq, orta üçün 5 saat və 1,5 qat fərq lazımdır. Xəta həddi minimum 1 kWh-dır. İllik qeyri-iş yükü ayrıca araşdırılır. Bu qaydalar statistik ehtimal vermir.
2. Məsələn, isti gündə yüksək sərf çillerlə yanaşı AHU, əlavə tədbir və ya qrafik dəyişikliyi ilə bağlı ola bilər. Hava, insan sayı və təqvimi tutuşdur. Səlahiyyətli mütəxəssislə alt-sayğacı, sonra bina idarəetmə sisteminin (BMS) jurnalını və faktiki işi yoxla. Məlumat yoxdursa səbəbini yaz.
3. Mühəndis qərarını əsaslandır. Təsdiqdən sonra müdaxilə bölməsində bildiriş və diaqnostika vaxtını Bakı vaxtı ilə yaz. Təmir davam edirsə son tarixi boş saxla. Dörd qeydi, avadanlığı, işin sübutunu və qorunan yüklərin yoxlanmasını daxil et. Hər yeniləmə müəllif, vaxt, qərar versiyası və fayl izləri ilə saxlanır.
4. İş bitəndə qeydi yenilə. Eyni binanın sonrakı saatlarını əhatə edən analizi seç. Mövcud idxal illik fayllarla işləyir. Yeni məlumat yüklədikdən sonra ilkin tapıntıya qayıdıb həmin analizi seç və müqayisəni yenidən saxla.

## Ölçmə və təsdiq

Bildirişdən əvvəlki 365 gün bazadır. Düzəlişdən sonrakı ilk tam saatdan 7, 14 və ya 28 tam gün tələb olunur. Hər saat üçün eyni gün rejimi və saatda temperatur fərqi maksimum 4 °C, doluluq fərqi maksimum 20% (ən az 5 nəfər güzəşt) olan ən yaxın 3–15 ölçünün medianı gözlənilən sərfdir. Əhatə 80%-dən aşağıdırsa nəticə verilmir.

Yalnız tutuşdurulmuş saatlar üzrə gözlənilən sərfdən faktiki sərf çıxılır. Mənfi nəticə artımdır. AZN fərqi tariflə hesablanır, təmir xərci daxil deyil. Fərq medianlardan mütləq yayınmaların medianları cəmindən kiçikdirsə və ya bərabərdirsə siqnal zəifdir. Üst-üstə düşən müdaxilələr toplanmır. Eyni vaxtda görülən işlərin təsirini tək sayğac ayırmır.

## Ssenarilər və pilot

Əvvəlki V2 tapıntıları ilə V4 orta–optimist potensialı 35,5–48,2 MWh/il idi. Canlı e360 mühərriki fərqli epizodlar seçir və simulyator nəticələri dəyişir. Oflayn nümunə V2 ilə yığılır. Ekspertin 7,91%-lik yuxarı həddi və yeni mövsüm hesabı ayrıca alternativlərdir. Qızdırıcı payı 40% ətrafında ±15 faiz bəndi kimi sınaqdan keçirilir. Saatlıq bölgü cari və əvvəlki üç temperatur ölçüsünə 40/30/20/10% çəki verir. Rütubət, günəş və xüsusi iş rejimləri üzrə ölçü daxil edilməyib. Təmir, tədbir və təmizlik günlərini jurnalla ayrıca yoxla.

Mövsüm modelində soyutma həddi 8/10/12%, AHU 8%-dir. İlkin 5 kW ehtiyat və yerində 24 saat gecikmə sınaq fərziyyələridir. Səhər geri artımı bir dəfə çıxılır. Server, İT, lift, təhlükəsizlik və komfort məhdudiyyətlərini sahədə təsdiqlə. Panel avadanlığa əmr vermir.

Bir binada 60–90 gün ərzində sayğac sərhədini, tarifi, müdaxilə vaxtını və müqayisə qaydalarını əvvəlcədən razılaşdır. Əvvəlcə bir tədbiri sına. Ölçü boşluqlarını, əlavə işləri və komfort şikayətlərini mühəndislə sənədləşdir. Əhatəni, qeyri-müəyyənliyi və xərcləri yoxladıqdan sonra digər binalara keç. IPMVP uyğunluğu ayrıca qiymətləndirilməlidir. Demo profil başlığı real autentifikasiya təmin etmir. İstehsaldan əvvəl fərdi giriş, səlahiyyətlər, BMS üçün yalnız oxuma və jurnalın mühafizəsi tələb olunur.

Sınaq üçün repo kökündə python demo.py ilə nümunələri yarat, Playwright və Edge quraşdır, sonra `python -m backend.check_engineering` işlət. Test ayrıca müvəqqəti bazada aparılır.
