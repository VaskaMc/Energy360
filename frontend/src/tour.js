// Driver.js 1.14.0, bundled locally for the standalone demo.
(() => {
  const start = document.querySelector("#tourStart");
  let tour;
  const stops = [
    ["#buildingSelect", "Bina və analiz", "Əvvəl binanı, sonra təhlil ediləcək məlumat dəstini seçin. Yeni bina üçün Excel faylını yükləyin."],
    ["#overview", "Dörd əsas göstərici", "Sayğac sərfiyyatını, modelin hesabladığı artıq yükü, tapıntıları və qənaət potensialını ayrı izləyin. Qənaət müdaxilədən sonra ölçülür."],
    ["#monthTabs", "Saatlara yaxından baxın", "Bir ay seçərək saatlıq qrafiki açın. Tünd xətt faktiki sərfi, mavi xətt gözlənilən səviyyəni göstərir."],
    [".energy-ring", "Avadanlıq bölgüsü", "Dairənin hər rəngi bir avadanlıq qrupunun illik payıdır. Ayrı-ayrı saatların səbəbini təsdiqləmək üçün əlavə ölçü lazımdır."],
    ["#askForm", "Azərbaycan dilində sual verin", "Məsələn, “İyulda çillerlə bağlı nə qədər israf olub?” yazın. Cavabdakı nömrə müvafiq tapıntını açır."],
    [".findings-panel .panel-header", "Tapıntıları süzgəcdən keçirin", "Status seçin, sonra sətir nömrəsini açın. Növbəti bölmədə həmin hadisənin izahını və oxşar saatları görəcəksiniz."],
    ["#inspTitle", "Sübutu yoxlayın", "Faktiki və gözlənilən sərfi tutuşdurun. Avadanlıqla bağlı ehtimalı iş jurnalı ilə yoxlayın."],
    ["#decisionStatusSelect", "Mühəndis qərarı", "Səbəbi qeyd edib qərar verin. Rədd edilən sətirlər standart ixracdan çıxarılır."],
    [".preset-bar", "Qənaəti hesablayın", "Orta və optimist ssenariləri müqayisə edin. ESCO xidmət payını, portfel isə illik lisenziyanı nəzərə alır."],
    [".export-group", "Nəticələri endirin", "Canlı rejimdə Excel və CSV, müstəqil demoda CSV seçin. Turu istənilən vaxt yenidən aça bilərsiniz."]
  ];
  start.addEventListener("click", () => {
    if (tour?.isActive()) return;
    const y = window.scrollY;
    const steps = stops.filter(([selector]) => {
      const el = document.querySelector(selector);
      return el && el.getClientRects().length && !el.disabled;
    }).map(([element,title,description]) => ({
      element, popover: {title, description, side:"bottom", align:"center"}
    }));
    tour = window.driver.js.driver({
      steps, showProgress:true, progressText:"{{current}} / {{total}}",
      nextBtnText:"İrəli →", prevBtnText:"← Geri", doneBtnText:"Bitir",
      allowKeyboardControl:true, disableActiveInteraction:true,
      smoothScroll:false, stagePadding:6, stageRadius:10, overlayColor:"#071f32",
      overlayOpacity:.68, popoverClass:"energy-tour",
      onPopoverRender: ({closeButton}) => closeButton.setAttribute("aria-label","Turu bağla"),
      onDestroyed: () => {
        start.focus({preventScroll:true});
        window.scrollTo(0,y);
      }
    });
    tour.drive();
  });
})();
